use crate::supervisor;
use serde_json::{json, Value};
use std::{
    collections::HashMap,
    io::{BufRead, BufReader, Write},
    os::windows::process::CommandExt,
    process::{Child, ChildStdin, Command, Stdio},
    sync::mpsc::{self, Sender},
    thread,
    time::{Duration, Instant},
};
use tauri::{AppHandle, Emitter, Manager};

type Reply = Result<Value, String>;
enum Message {
    Request(String, Value, Sender<Reply>),
    Incoming(u64, Value),
    End(u64),
    Notify(u64, String, Value),
    Quit,
}

#[derive(Clone)]
pub struct Bridge(Sender<Message>);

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

struct Worker {
    child: Child,
    input: ChildStdin,
}
impl Drop for Worker {
    fn drop(&mut self) {
        let _ = self.child.kill();
        let _ = self.child.wait();
    }
}

fn spawn(app: &AppHandle, tx: Sender<Message>, generation: u64) -> Result<Worker, String> {
    let exe = std::env::current_exe()
        .map_err(|e| e.to_string())?
        .with_file_name("engine.exe");
    let base = app.path().app_local_data_dir().map_err(|e| e.to_string())?;
    let folder = if diagnostic() {
        base.join("diagnostics")
    } else {
        base
    };
    let mut child = Command::new(exe)
        .arg(folder)
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::null())
        .creation_flags(0x08000000)
        .spawn()
        .map_err(|e| format!("Could not launch engine.exe: {e}"))?;
    let mut output = BufReader::new(child.stdout.take().unwrap());
    let input = child.stdin.take().unwrap();
    let mut worker = Worker { child, input };
    write(
        &mut worker.input,
        json!({"jsonrpc":"2.0","id":0,"method":"hello","params":{}}),
    )?;
    let mut line = String::new();
    output.read_line(&mut line).map_err(|e| e.to_string())?;
    let greeting: Value = serde_json::from_str(&line)
        .map_err(|_| "Worker failed at startup. Check the _internal folder.")?;
    if greeting["id"] != 0 || response(&greeting)?["protocol"] != 1 {
        return Err("Incompatible engine protocol".into());
    }
    thread::spawn(move || {
        for line in output.lines().map_while(Result::ok) {
            let Ok(data) = serde_json::from_str::<Value>(&line) else {
                break;
            };
            if data["jsonrpc"] != "2.0" || tx.send(Message::Incoming(generation, data)).is_err() {
                break;
            }
        }
        let _ = tx.send(Message::End(generation));
    });
    Ok(worker)
}

pub fn diagnostic() -> bool {
    std::env::args().any(|a| a == "--diagnose")
}

fn check_agent() -> Option<&'static str> {
    if !diagnostic() {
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

fn terminal(app: &AppHandle, tx: Sender<Message>, generation: u64, spec: Value) {
    let id = spec["id"].clone();
    let sink = app.clone();
    let sender = tx.clone();
    let tick = std::sync::Mutex::new(Instant::now());
    if let Err(error) = supervisor::start(spec, move |name, data| {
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
            json!({"id":id,"code":-1,"error":error}),
        ));
    }
    measure(app);
}

fn record(app: &AppHandle, label: &str, value: Value) {
    if !diagnostic() {
        return;
    }
    if let Ok(dir) = app.path().app_local_data_dir() {
        let dir = dir.join("diagnostics");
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
        let handle = Self(tx.clone());
        // Load the worker in parallel with WebView2. CLI probes run off the request path.
        let _ = tx.send(Message::Request(
            "prepare".into(),
            json!({}),
            mpsc::channel().0,
        ));
        thread::spawn(move || {
            let mut worker: Option<Worker> = None;
            let mut generation = 0;
            let mut counter = 0u64;
            let mut waiting = HashMap::<u64, Sender<Reply>>::new();
            let mut busy = false;
            let mut serving_mcp = false;
            let mut brain_busy = false;
            let mut first_view = true;
            let mut last = Instant::now();
            loop {
                let message =
                    if worker.is_none() || serving_mcp || brain_busy || busy || !waiting.is_empty()
                    {
                        match rx.recv() {
                            Ok(v) => v,
                            Err(_) => break,
                        }
                    } else {
                        match rx.recv_timeout(Duration::from_secs(60)) {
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
                        if let Some(w) = worker.as_mut() {
                            if write(
                                &mut w.input,
                                json!({"jsonrpc":"2.0","method":method,"params":params}),
                            )
                            .is_err()
                            {
                                worker.take();
                            }
                        }
                    }
                    Message::Request(method, params, reply) => {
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
                        if let Err(e) = write(&mut worker.as_mut().unwrap().input, packet) {
                            let _ = reply.send(Err(e));
                            worker.take();
                        } else {
                            waiting.insert(counter, reply);
                        }
                    }
                    Message::End(g) if g == generation => {
                        supervisor::shutdown();
                        worker.take();
                        busy = false;
                        serving_mcp = false;
                        brain_busy = false;
                        for (_, reply) in waiting.drain() {
                            let _ = reply.send(Err("Worker disconnected".into()));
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
                                let _ = reply.send(result);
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
                                        let secret =
                                            crate::vault::fetch(id, provider).unwrap_or_default();
                                        if let Some(w) = worker.as_mut() {
                                            let packet = json!({"jsonrpc":"2.0","method":"credential.reply","params":{"request":request,"key":secret}});
                                            if write(&mut w.input, packet).is_err() {
                                                worker.take();
                                            }
                                        }
                                    }
                                }
                                "pty.start" => terminal(&app, tx.clone(), generation, body),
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
                                "busy" => busy = body["active"].as_bool().unwrap_or(true),
                                "brain.busy" => {
                                    brain_busy = body["active"].as_bool().unwrap_or(false)
                                }
                                "brain.progress" | "brain.state" | "brain.token" | "changed"
                                | "output" => {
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

    pub fn call(&self, method: String, params: Value) -> Reply {
        let (tx, rx) = mpsc::channel();
        self.0
            .send(Message::Request(method, params, tx))
            .map_err(|_| "Worker offline")?;
        rx.recv_timeout(Duration::from_secs(125))
            .map_err(|_| "No response from worker".to_string())?
    }

    pub fn shutdown(&self) {
        let _ = self.0.send(Message::Quit);
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn rejects_malformed_replies() {
        assert!(response(&json!({"id":1,"result":true})).is_err());
        assert_eq!(
            response(&json!({"jsonrpc":"2.0","id":1,"result":42})),
            Ok(json!(42))
        );
    }
}
