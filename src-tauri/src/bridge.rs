use crate::supervisor;
use serde_json::{json, Value};
use std::{
    collections::HashMap,
    io::{BufRead, BufReader, Write},
    os::windows::process::CommandExt,
    path::PathBuf,
    process::{Child, ChildStdin, Command, Stdio},
    sync::mpsc::{self, Sender},
    thread,
    time::{Duration, Instant},
};
use tauri::{AppHandle, Emitter, Manager};

type Reply = Result<Value, String>;
enum Message {
    Request(String, Value, Sender<Reply>, Option<Ticket>),
    Incoming(u64, Value),
    End(u64),
    Notify(u64, String, Value),
    Quit,
}

#[derive(Clone)]
pub struct Bridge(Sender<Message>, AppHandle);

fn write(input: &mut ChildStdin, data: Value) -> Result<(), String> {
    writeln!(input, "{data}")
        .and_then(|_| input.flush())
        .map_err(|e| e.to_string())
}

fn response(data: &Value) -> Reply {
    if data["jsonrpc"] != "2.0" || !data["id"].is_u64() {
        return Err("Invalid response envelope".into());
    }
    if let Some(msg) = data["error"]["message"].as_str() {
        return Err(msg.into());
    }
    data.get("result").cloned().ok_or("Missing result".into())
}

const MAX_LINE: u64 = 16 * 1024 * 1024;
const HANDSHAKE: Duration = Duration::from_secs(20);

fn frame(reader: &mut impl BufRead, limit: u64) -> std::io::Result<Value> {
    use std::io::{Error, ErrorKind, Read};
    let mut buf = Vec::new();
    reader.take(limit + 1).read_until(b'\n', &mut buf)?;
    if buf.len() as u64 > limit || buf.last() != Some(&b'\n') {
        return Err(Error::new(
            ErrorKind::InvalidData,
            "Worker closed or exceeded frame limit",
        ));
    }
    let packet: Value = serde_json::from_slice(&buf)?;
    if packet["jsonrpc"] != "2.0" || (!packet["id"].is_u64() && !packet["method"].is_string()) {
        return Err(Error::new(
            ErrorKind::InvalidData,
            "Malformed worker envelope",
        ));
    }
    Ok(packet)
}

// Never persist raw stack frames, paths, command arguments, provider text
// or unrecognized content. Keep exception classes and sanitized markers.
fn safe_stderr(input: &[u8]) -> String {
    let text = String::from_utf8_lossy(input);
    // engine.main.problem emits a fixed context, exception class and
    // function:line. Never preserve the exception value itself.
    if let Some((stage, detail)) = text.trim().split_once(": ") {
        if matches!(
            stage,
            "request" | "posted callback" | "notification" | "error reply" | "reap state"
        ) {
            if let Some((kind, location)) = detail.split_once(" in ") {
                if let Some((_, line)) = location.rsplit_once(':') {
                    if let Ok(number) = line.parse::<u32>() {
                        let class = safe_stderr(kind.as_bytes());
                        return format!("{stage} at line {number}: {class}");
                    }
                }
            }
        }
    }
    let code = text.trim().split([':', ' ']).next().unwrap_or("");
    match code {
        "Traceback"
        | "OSError"
        | "PermissionError"
        | "FileNotFoundError"
        | "RuntimeError"
        | "ValueError"
        | "ModuleNotFoundError"
        | "sqlite3.OperationalError"
        | "TypeError"
        | "UnicodeError"
        | "KeyError"
        | "ConnectionError"
        | "TimeoutError"
        | "MemoryError"
        | "BrokenPipeError"
        | "ImportError"
        | "AttributeError"
        | "RecursionError"
        | "AssertionError"
        | "sqlite3.DatabaseError" => format!("{code} [details redacted]"),
        _ if text.starts_with("[PYI-") => "Python bootloader error [details redacted]".into(),
        _ => "[worker stderr redacted]".into(),
    }
}

fn stderr_tail(folder: PathBuf, stream: std::process::ChildStderr) {
    use std::{
        fs::OpenOptions,
        io::{Read, Seek},
    };
    let mut source = BufReader::new(stream);
    let mut tail = std::collections::VecDeque::<String>::new();
    let mut log = None;
    let mut chunk = Vec::new();
    loop {
        chunk.clear();
        if !matches!(
            source.by_ref().take(4096).read_until(b'\n', &mut chunk),
            Ok(1..)
        ) {
            break;
        }
        if log.is_none() {
            let path = folder.join(format!(
                "engine-stderr-{}-{}.log",
                std::process::id(),
                std::time::SystemTime::now()
                    .duration_since(std::time::UNIX_EPOCH)
                    .unwrap_or_default()
                    .as_millis()
            ));
            log = OpenOptions::new()
                .create_new(true)
                .write(true)
                .open(path)
                .ok();
        }
        let entry = safe_stderr(&chunk);
        if tail.back() == Some(&entry) {
            continue;
        }
        if tail.len() >= 24 {
            tail.pop_front();
        }
        tail.push_back(entry);
        if let Some(log) = log.as_mut() {
            if log.set_len(0).is_ok() && log.rewind().is_ok() {
                for line in &tail {
                    let _ = writeln!(log, "{line}");
                }
            }
        }
    }
}

struct Worker {
    child: Child,
    input: mpsc::SyncSender<Value>,
    _group: std::os::windows::io::OwnedHandle,
}

impl Drop for Worker {
    fn drop(&mut self) {
        let _ = self.child.kill();
        let _ = self.child.wait();
    }
}

fn smoke_test() -> bool {
    diagnostic() && std::env::args().any(|a| a == "--ui-smoke")
}

fn workspace_home(app: &AppHandle) -> Result<PathBuf, String> {
    // scripts/packaged_smoke.py supplies a fresh process-private TEMP and
    // WebView2 profile. Keep the owner's workspace and diagnostics untouched.
    if smoke_test() {
        return Ok(std::env::temp_dir().join(format!("ui-smoke-{}", std::process::id())));
    }
    let base = app.path().app_local_data_dir().map_err(|e| e.to_string())?;
    Ok(if diagnostic() {
        base.join("diagnostics")
    } else {
        base
    })
}

fn spawn(app: &AppHandle, tx: Sender<Message>, generation: u64) -> Result<Worker, String> {
    use windows_sys::Win32::System::Threading::{CREATE_NO_WINDOW, CREATE_SUSPENDED};
    let exe = std::env::current_exe()
        .map_err(|e| e.to_string())?
        .with_file_name("engine.exe");
    let folder = workspace_home(app)?;
    std::fs::create_dir_all(&folder).map_err(|e| e.to_string())?;
    let mut env = crate::console::base_env();
    for key in [
        "ORCHESTRATOR_MCP_TOKEN",
        "ORCHESTRATOR_MCP_PROJECT",
        "ORCHESTRATOR_MCP_AGENTS",
        "CODEX_HOME",
        "CLAUDE_CONFIG_DIR",
        "T3CODE_HOME",
    ] {
        if smoke_test() {
            continue;
        }
        if let Ok(value) = std::env::var(key) {
            env.insert(key.into(), value);
        }
    }
    let group = supervisor::job().map_err(|e| e.to_string())?;
    let mut child = Command::new(exe)
        .arg(&folder)
        .env_clear()
        .envs(env)
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .creation_flags(CREATE_NO_WINDOW | CREATE_SUSPENDED)
        .spawn()
        .map_err(|e| format!("Could not launch engine.exe: {e}"))?;
    if let Err(e) = supervisor::attach_worker(&group, &child) {
        let _ = child.kill();
        let _ = child.wait();
        return Err(format!("Cannot supervise the worker: {e}"));
    }
    let mut output = BufReader::new(child.stdout.take().unwrap());
    let mut stdin = child.stdin.take().unwrap();
    let stderr = child.stderr.take().unwrap();
    let (input, outbound) = mpsc::sync_channel::<Value>(64);
    let worker = Worker {
        child,
        input,
        _group: group,
    };
    thread::spawn(move || stderr_tail(folder, stderr));
    let (ready, handshake) = mpsc::sync_channel(1);
    write(
        &mut stdin,
        json!({"jsonrpc":"2.0","id":0,"method":"hello","params":{}}),
    )?;
    let failed = tx.clone();
    thread::spawn(move || {
        while let Ok(data) = outbound.recv() {
            if write(&mut stdin, data).is_err() {
                let _ = failed.send(Message::End(generation));
                break;
            }
        }
    });
    thread::spawn(move || {
        let Ok(greeting) = frame(&mut output, 65536) else {
            return;
        };
        if ready.send(greeting).is_err() {
            return;
        }
        while let Ok(data) = frame(&mut output, MAX_LINE) {
            if tx.send(Message::Incoming(generation, data)).is_err() {
                return;
            }
        }
        let _ = tx.send(Message::End(generation));
    });
    let greeting=handshake.recv_timeout(HANDSHAKE).map_err(|_|"Worker startup failed or exceeded 20 seconds. Check the engine stderr log in local app data.")?;
    if greeting["id"] != 0 || response(&greeting)?["protocol"] != 1 {
        return Err("Incompatible engine protocol".into());
    }
    Ok(worker)
}

fn timeout(method: &str) -> Duration {
    Duration::from_secs(match method {
        "agent.install" => 300,
        "agent.plan" | "chat" | "report.action" | "reports.summary" | "agent.test"
        | "brain.manage" | "voice.control" => 210,
        "bootstrap" | "settings.location" | "project.add" | "report.diff" | "agent.save" => 125,
        "run.stop" | "chat.cancel" | "goal.control" | "run.log" => 35,
        _ => 65,
    })
}

#[derive(Clone, PartialEq)]
struct Ticket {
    id: String,
    fingerprint: [u8; 32],
}

impl Ticket {
    fn create(method: &str, params: &Value, id: Option<String>) -> Result<Option<Self>, String> {
        use sha2::{Digest, Sha256};
        let Some(id) = id else { return Ok(None) };
        if id.is_empty()
            || id.len() > 100
            || !id
                .bytes()
                .all(|b| b.is_ascii_alphanumeric() || matches!(b, b'_' | b'-' | b':'))
        {
            return Err("Invalid request ID".into());
        }
        let mut hash = Sha256::new();
        hash.update(method.as_bytes());
        hash.update([0]);
        hash.update(serde_json::to_vec(params).map_err(|e| e.to_string())?);
        Ok(Some(Self {
            id,
            fingerprint: hash.finalize().into(),
        }))
    }
}

struct Pending {
    method: String,
    ticket: Option<Ticket>,
    replies: Vec<Sender<Reply>>,
}
type Recent = std::collections::VecDeque<(Ticket, Instant, Reply)>;

impl Pending {
    fn finish(self, recent: &mut Recent, reply: Reply) {
        for target in self.replies {
            let _ = target.send(reply.clone());
        }
        if matches!(
            self.method.as_str(),
            "bootstrap" | "reports.page" | "history" | "run.log"
        ) {
            return;
        }
        if let Some(ticket) = self.ticket {
            // Keep a tombstone for large responses or a connection drop.
            // Retrying a timed-out mutation must never dispatch it a second time.
            let cached = if serde_json::to_vec(&reply).is_ok_and(|v| v.len() <= 65536) {
                reply
            } else {
                Err("Request already completed. Refresh the workspace for its result.".into())
            };
            recent.push_back((ticket, Instant::now(), cached));
            if recent.len() > 128 {
                recent.pop_front();
            }
        }
    }
}

fn duplicate(
    ticket: &Option<Ticket>,
    reply: &Sender<Reply>,
    waiting: &mut HashMap<u64, Pending>,
    recent: &mut Recent,
) -> bool {
    let Some(token) = ticket.as_ref() else {
        return false;
    };
    let conflict = Err("Request ID already used with different inputs".to_string());
    recent.retain(|(_, time, _)| time.elapsed() < Duration::from_secs(900));
    if let Some((stored, _, result)) = recent.iter().find(|(id, _, _)| id.id == token.id) {
        let _ = reply.send(if stored == token {
            result.clone()
        } else {
            conflict
        });
        return true;
    }
    if let Some(pending) = waiting
        .values_mut()
        .find(|p| p.ticket.as_ref().is_some_and(|id| id.id == token.id))
    {
        if pending.ticket != *ticket {
            let _ = reply.send(conflict);
        } else if pending.replies.len() >= 8 {
            let _ = reply.send(Err("Request already in progress".into()));
        } else {
            pending.replies.push(reply.clone());
        }
        return true;
    }
    false
}

pub fn diagnostic() -> bool {
    std::env::args().any(|a| a == "--diagnose")
}

fn check_agent() -> Option<&'static str> {
    if !diagnostic() || smoke_test() {
        return None;
    }
    if std::env::args().any(|a| a == "--test-codex") {
        Some("codex")
    } else if std::env::args().any(|a| a == "--test-agy") {
        Some("agy")
    } else {
        None
    }
}

fn terminal(
    scope: &supervisor::Scope,
    app: &AppHandle,
    tx: Sender<Message>,
    generation: u64,
    mut spec: Value,
) {
    let id = spec["id"].clone();
    let attempt = spec
        .as_object_mut()
        .and_then(|p| p.remove("attempt"))
        .filter(Value::is_string);
    let failed_attempt = attempt.clone();
    let sink = app.clone();
    let sender = tx.clone();
    let tick = std::sync::Mutex::new(Instant::now());
    if let Err(error) = supervisor::start(scope, spec, move |name, mut data| {
        if let Some(tag) = &attempt {
            data["attempt"] = tag.clone();
        }
        if name == "pty.output" {
            let _ = sink.emit("output", data);
            if let Ok(mut then) = tick.lock() {
                if then.elapsed() >= Duration::from_secs(2) {
                    measure(&sink);
                    *then = Instant::now();
                }
            }
        } else if name == "pty.exit" {
            measure(&sink);
            let _ = sender.send(Message::Notify(generation, name.into(), data));
        }
    }) {
        let _ = tx.send(Message::Notify(
            generation,
            "pty.exit".into(),
            json!({"id":id,"code":-1,"error":error,"attempt":failed_attempt}),
        ));
    }
    measure(app);
}

fn record(app: &AppHandle, label: &str, value: Value) {
    if !diagnostic() {
        return;
    }
    if let Ok(dir) = workspace_home(app) {
        let _ = std::fs::create_dir_all(&dir);
        let file = dir.join("last.jsonl");
        if let Ok(mut f) = std::fs::OpenOptions::new()
            .create(true)
            .write(true)
            .truncate(label == "start")
            .append(label != "start")
            .open(file)
        {
            let _ = writeln!(f, "{}", json!({"event":label,"value":value}));
        }
    }
}

fn measure(app: &AppHandle) -> Value {
    let stats = supervisor::memory();
    let _ = app.emit("stats", &stats);
    stats
}

impl Bridge {
    pub fn start(app: AppHandle, start: Instant) -> Self {
        record(&app, "start", json!(app.package_info().version.to_string()));
        let (tx, rx) = mpsc::channel();
        let handle = Self(tx.clone(), app.clone());
        // Load the worker in parallel with WebView2. CLI probes run off the request path.
        let _ = tx.send(Message::Request(
            "prepare".into(),
            json!({}),
            mpsc::channel().0,
            None,
        ));
        thread::spawn(move || {
            let mut worker: Option<Worker> = None;
            let mut generation = 0;
            let mut counter = 0u64;
            let mut waiting = HashMap::<u64, Pending>::new();
            let mut recent = Recent::new();
            let mut scope = supervisor::Scope::default();
            let mut reap = false;
            let mut busy = false;
            let mut serving_mcp = false;
            let mut brain_busy = false;
            // Preview receipts and chat approval tokens are memory-only.
            // Match the engine's five-minute expiry before starting fresh.
            let mut keep_until = Instant::now();
            let mut first_view = true;
            let mut last = Instant::now();
            loop {
                let message = if worker.is_none()
                    || !reap
                    || serving_mcp
                    || brain_busy
                    || busy
                    || !waiting.is_empty()
                {
                    match rx.recv() {
                        Ok(v) => v,
                        Err(_) => break,
                    }
                } else {
                    let idle = Duration::from_secs(60)
                        .max(keep_until.saturating_duration_since(Instant::now()));
                    match rx.recv_timeout(idle) {
                        Ok(v) => v,
                        Err(mpsc::RecvTimeoutError::Timeout) => {
                            worker.take();
                            let stats = measure(&app);
                            if diagnostic() {
                                record(&app, "idle", stats);
                                app.exit(0)
                            }
                            continue;
                        }
                        Err(_) => break,
                    }
                };
                match message {
                    Message::Quit => break,
                    Message::Notify(g, method, params) if g == generation => {
                        if let Some(w) = &worker {
                            if w.input
                                .try_send(json!({"jsonrpc":"2.0","method":method,"params":params}))
                                .is_err()
                            {
                                let _ = tx.send(Message::End(g));
                            }
                        }
                    }
                    Message::Request(method, params, reply, ticket) => {
                        if duplicate(&ticket, &reply, &mut waiting, &mut recent) {
                            continue;
                        }
                        if waiting.len() >= 128 {
                            let _=reply.send(Err("Too many requests. Try again when the current operation completes.".into()));
                            continue;
                        }
                        if method == "bootstrap" && first_view {
                            first_view = false;
                            record(
                                &app,
                                "webviewRequest",
                                json!({"ms": start.elapsed().as_millis()}),
                            );
                        }
                        if worker.is_none() {
                            let spawn_at = Instant::now();
                            generation += 1;
                            match spawn(&app, tx.clone(), generation) {
                                Ok(w) => {
                                    reap = false;
                                    if first_view || counter == 0 {
                                        if let Ok(home) = workspace_home(&app) {
                                            scope = supervisor::Scope::initialize(&home);
                                        }
                                    }
                                    worker = Some(w);
                                    record(
                                        &app,
                                        "workerReady",
                                        json!({"ms": start.elapsed().as_millis(), "spawnAndHandshakeMs": spawn_at.elapsed().as_millis()}),
                                    );
                                }
                                Err(e) => {
                                    if diagnostic() {
                                        record(&app, "failure", json!(e));
                                        app.exit(1)
                                    }
                                    let _ = reply.send(Err(e));
                                    continue;
                                }
                            }
                        }
                        counter += 1;
                        let packet =
                            json!({"jsonrpc":"2.0","id":counter,"method":method,"params":params});
                        if worker.as_ref().unwrap().input.try_send(packet).is_err() {
                            let _ = reply.send(Err(
                                "Worker queue unavailable. Refresh before retrying.".into(),
                            ));
                        } else {
                            waiting.insert(
                                counter,
                                Pending {
                                    method,
                                    ticket,
                                    replies: vec![reply],
                                },
                            );
                        }
                    }
                    Message::End(g) if g == generation => {
                        generation += 1;
                        supervisor::shutdown();
                        worker.take();
                        reap = false;
                        busy = false;
                        serving_mcp = false;
                        brain_busy = false;
                        for (_, reply) in waiting.drain() {
                            reply.finish(&mut recent,Err("Worker disconnected. Check its log and workspace before retrying.".into()));
                        }
                    }
                    Message::Incoming(g, data) if g == generation => {
                        if let Some(id) = data["id"].as_u64() {
                            let result = response(&data);
                            if diagnostic() && id == 2 {
                                record(
                                    &app,
                                    "bootstrap",
                                    json!({"ms":start.elapsed().as_millis(),"agents":result.as_ref().ok().and_then(|d|d["agents"].as_array()).map(Vec::len)}),
                                );
                                if let Some(agent) = check_agent() {
                                    let _ = tx.send(Message::Request(
                                        "agent.test".into(),
                                        json!({"id":agent}),
                                        mpsc::channel().0,
                                        None,
                                    ));
                                }
                                let test = app.clone();
                                thread::spawn(move || {
                                    thread::sleep(Duration::from_secs(3));
                                    record(&test, "awake", measure(&test));
                                    if check_agent().is_some() {
                                        return;
                                    }
                                    if !std::env::args().any(|a| a == "--measure-idle") {
                                        test.exit(0)
                                    } else {
                                        thread::sleep(Duration::from_secs(22));
                                        let first = supervisor::memory();
                                        thread::sleep(Duration::from_secs(25));
                                        let second = supervisor::memory();
                                        if first["processes"] == second["processes"] {
                                            let delta =
                                                second["cpuMs"].as_f64().unwrap_or_default()
                                                    - first["cpuMs"].as_f64().unwrap_or_default();
                                            if delta >= 0. {
                                                record(
                                                    &test,
                                                    "idleCpuPercentOfOneCore",
                                                    json!(delta / 250.),
                                                );
                                            }
                                        }
                                    }
                                });
                            }
                            if let Some(reply) = waiting.remove(&id) {
                                if let Ok(body) = &result {
                                    if reply.method == "agent.plan"
                                        || (reply.method == "chat" && body["token"].is_string())
                                    {
                                        keep_until = Instant::now() + Duration::from_secs(300);
                                    }
                                    if reply.method == "bootstrap" {
                                        // A broken or missing pointer may have made the engine
                                        // fall back to its own home. Accept only that known path
                                        // in addition to the user's persisted workspace.
                                        if let (Ok(home), Some(root)) = (
                                            workspace_home(&app),
                                            body["settings"]["dataDir"].as_str(),
                                        ) {
                                            if home == std::path::Path::new(root) {
                                                scope.set_workspace(root);
                                            }
                                        }
                                        for project in
                                            body["projects"].as_array().into_iter().flatten()
                                        {
                                            if let Some(path) = project["path"].as_str() {
                                                scope.register(path);
                                            }
                                        }
                                    } else if reply.method == "project.add" {
                                        if let Some(path) = body["path"].as_str() {
                                            scope.register(path);
                                        }
                                    } else if reply.method == "settings.location" {
                                        if let Ok(home) = workspace_home(&app) {
                                            scope = supervisor::Scope::initialize(&home);
                                        }
                                    }
                                }
                                reply.finish(&mut recent, result);
                            }
                            measure(&app);
                        } else if let (Some(method), Some(params)) =
                            (data["method"].as_str(), data["params"].as_object())
                        {
                            let body = Value::Object(params.clone());
                            match method {
                                "credential" => {
                                    if let (Some(request), Some(id), Some(provider)) = (
                                        body["request"].as_str(),
                                        body["agent"].as_str(),
                                        body["provider"].as_str(),
                                    ) {
                                        let reply = match crate::vault::fetch(id, provider) {
                                            Ok(secret) => json!({"request":request,"key":secret}),
                                            Err(error) => json!({"request":request,"error":error}),
                                        };
                                        if let Some(w) = &worker {
                                            let packet = json!({"jsonrpc":"2.0","method":"credential.reply","params":reply});
                                            if w.input.try_send(packet).is_err() {
                                                let _ = tx.send(Message::End(g));
                                            }
                                        }
                                    }
                                }
                                "pty.start" => terminal(&scope, &app, tx.clone(), generation, body),
                                "pty.stop" => {
                                    if let Some(id) = body["id"].as_str() {
                                        if let Err(e) = supervisor::stop(id) {
                                            let _ = app.emit("stop-error", e);
                                        }
                                    }
                                }
                                "test.result" if check_agent().is_some() => {
                                    record(&app, "connection", body);
                                    record(&app, "afterTest", measure(&app));
                                    app.exit(0);
                                }
                                "mcp.ready" => {
                                    serving_mcp = body["active"].as_bool().unwrap_or(false)
                                }
                                "profile.detection" => record(&app, "detection", body),
                                "worker.reap" => reap = body["allowed"].as_bool().unwrap_or(false),
                                "busy" => busy = body["active"].as_bool().unwrap_or(true),
                                "brain.busy" => {
                                    brain_busy = body["active"].as_bool().unwrap_or(false)
                                }
                                "brain.progress" | "brain.state" | "brain.token" | "changed"
                                | "voice.state" | "voice.transcript" | "output" => {
                                    let _ = app.emit(method, body);
                                }
                                _ => {}
                            }
                            if last.elapsed() > Duration::from_secs(2) {
                                measure(&app);
                                last = Instant::now();
                            }
                        }
                    }
                    _ => {}
                }
            }
        });
        handle
    }

    pub fn call(&self, method: String, params: Value, request_id: Option<String>) -> Reply {
        let limit = timeout(&method);
        let ticket = Ticket::create(&method, &params, request_id.clone())?;
        let (tx, rx) = mpsc::channel();
        self.0
            .send(Message::Request(method.clone(), params, tx, ticket))
            .map_err(|_| "Worker offline")?;
        let short = Duration::from_secs(4);
        match rx.recv_timeout(short) {
            Ok(reply) => reply,
            Err(mpsc::RecvTimeoutError::Disconnected) => Err("Worker disconnected".into()),
            Err(mpsc::RecvTimeoutError::Timeout) => {
                let _ = self.1.emit(
                    "rpc.waiting",
                    json!({"method":method,"requestId":request_id}),
                );
                rx.recv_timeout(limit-short)
                    .map_err(|_|format!("No reply to {method} within {}s. Work may still be running. Refresh before submitting again.",limit.as_secs()))?
            }
        }
    }

    pub fn shutdown(&self) {
        let _ = self.0.send(Message::Quit);
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn rejects_oversize_partial_and_malformed_frames() {
        let valid = b"{\"jsonrpc\":\"2.0\",\"id\":0,\"result\":true}\n";
        assert_eq!(frame(&mut &valid[..], valid.len() as u64).unwrap()["id"], 0);
        assert!(frame(&mut &valid[..], valid.len() as u64 - 1).is_err());
        assert!(frame(&mut &valid[..valid.len() - 1], 1024).is_err());
        assert!(frame(&mut &b"{}\n"[..], 1024).is_err());
    }
    #[test]
    fn redacts_stderr_and_distinguishes_deadlines() {
        for input in [
            "RuntimeError: sk-secret",
            "https://key:user@host",
            "    token = sk-secret",
            "Traceback secret",
        ] {
            let line = safe_stderr(input.as_bytes());
            assert!(!line.contains("secret") && !line.contains("host"));
        }
        assert_eq!(
            safe_stderr(b"posted callback: ValueError in secret:581"),
            "posted callback at line 581: ValueError [details redacted]"
        );
        assert!(timeout("agent.install") > timeout("agent.plan"));
        assert!(timeout("chat") > timeout("run.log"));
    }
    #[test]
    fn retries_join_the_original_request_and_replay_its_result() {
        let mut recent = Recent::new();
        let token =
            Ticket::create("chat", &json!({"prompt":"new"}), Some("abc-123".into())).unwrap();
        let (tx, rx) = mpsc::channel();
        let mut waiting = HashMap::from([(
            1,
            Pending {
                method: "chat".into(),
                ticket: token.clone(),
                replies: vec![tx.clone()],
            },
        )]);
        assert!(duplicate(&token, &tx, &mut waiting, &mut recent));
        let result = Ok(json!({"id":"once"}));
        waiting
            .remove(&1)
            .unwrap()
            .finish(&mut recent, result.clone());
        assert_eq!(rx.recv().unwrap(), result);
        assert_eq!(rx.recv().unwrap(), result);
        assert!(duplicate(&token, &tx, &mut waiting, &mut recent));
        assert_eq!(rx.recv().unwrap(), result);
        let conflict =
            Ticket::create("chat", &json!({"prompt":"changed"}), Some("abc-123".into())).unwrap();
        assert!(duplicate(&conflict, &tx, &mut waiting, &mut recent));
        assert!(rx.recv().unwrap().is_err());
        assert!(!duplicate(&None, &tx, &mut waiting, &mut recent));
    }
    #[test]
    fn rejects_malformed_replies() {
        assert!(response(&json!({"id":1,"result":true})).is_err());
        assert_eq!(
            response(&json!({"jsonrpc":"2.0","id":1,"result":42})),
            Ok(json!(42))
        );
    }
}
