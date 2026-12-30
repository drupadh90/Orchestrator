//! Windows process supervision. Capture a snapshot on demand, never on a timer.
use crate::console;
use serde_json::{json, Value};
use std::{
    collections::{HashMap, HashSet},
    fs::File,
    io::{self, Read, Write},
    mem::size_of,
    os::windows::io::{AsRawHandle, FromRawHandle, OwnedHandle},
    path::{Path, PathBuf},
    sync::{mpsc, Arc, LazyLock, Mutex},
    thread,
    time::{Duration, Instant},
};
use windows_sys::Win32::{
    Foundation::{CloseHandle, INVALID_HANDLE_VALUE},
    System::{
        Diagnostics::ToolHelp::{
            CreateToolhelp32Snapshot, Process32FirstW, Process32NextW, PROCESSENTRY32W,
            TH32CS_SNAPPROCESS,
        },
        JobObjects::{
            CreateJobObjectW, JobObjectExtendedLimitInformation, SetInformationJobObject,
            TerminateJobObject, JOBOBJECT_EXTENDED_LIMIT_INFORMATION,
            JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE,
        },
        ProcessStatus::{
            GetProcessMemoryInfo, PROCESS_MEMORY_COUNTERS, PROCESS_MEMORY_COUNTERS_EX2,
        },
        Threading::{OpenProcess, PROCESS_QUERY_LIMITED_INFORMATION},
    },
};

type Children = HashMap<u32, Vec<u32>>;

fn children() -> Children {
    let mut tree = Children::new();
    // SAFETY: each call writes into one initialized entry of the requested size.
    // The snapshot is exclusively owned here and closed after enumeration.
    unsafe {
        let snapshot = CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0);
        if snapshot == INVALID_HANDLE_VALUE {
            return tree;
        }
        let mut entry = PROCESSENTRY32W {
            dwSize: size_of::<PROCESSENTRY32W>() as u32,
            ..Default::default()
        };
        let mut more = Process32FirstW(snapshot, &mut entry);
        while more != 0 {
            tree.entry(entry.th32ParentProcessID)
                .or_default()
                .push(entry.th32ProcessID);
            more = Process32NextW(snapshot, &mut entry);
        }
        CloseHandle(snapshot);
    }
    tree
}

fn resident(pid: u32) -> Option<(usize, bool, u64)> {
    // SAFETY: the output buffer has room for EX2 and therefore also its base
    // struct. Query-only handles are not inherited and have a single owner.
    unsafe {
        let process = OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, 0, pid);
        if process.is_null() {
            return None; // A descendant can exit after the snapshot.
        }
        let mut info = PROCESS_MEMORY_COUNTERS_EX2::default();
        let ptr = (&raw mut info).cast();
        let result = if GetProcessMemoryInfo(
            process,
            ptr,
            size_of::<PROCESS_MEMORY_COUNTERS_EX2>() as u32,
        ) != 0
            && info.PrivateWorkingSetSize > 0
        {
            Some((info.PrivateWorkingSetSize, true))
        } else if GetProcessMemoryInfo(process, ptr, size_of::<PROCESS_MEMORY_COUNTERS>() as u32)
            != 0
        {
            // Older Windows builds lack private working set support. Use a
            // conservative resident total, never the pagefile commit charge.
            Some((info.WorkingSetSize, false))
        } else {
            None
        };
        use windows_sys::Win32::{Foundation::FILETIME, System::Threading::GetProcessTimes};
        let mut created = FILETIME::default();
        let mut exited = FILETIME::default();
        let mut kernel = FILETIME::default();
        let mut user = FILETIME::default();
        GetProcessTimes(process, &mut created, &mut exited, &mut kernel, &mut user);
        let ticks = |t: FILETIME| ((t.dwHighDateTime as u64) << 32) | t.dwLowDateTime as u64;
        CloseHandle(process);
        result.map(|(b, exact)| (b, exact, ticks(kernel) + ticks(user)))
    }
}

fn partition(tree: Children, root: u32, agents: &HashMap<u32, String>) -> Vec<(u32, Option<&str>)> {
    let mut result = Vec::new();
    let mut stack = vec![(root, None)];
    let mut seen = HashSet::new();
    while let Some((pid, parent)) = stack.pop() {
        if seen.insert(pid) {
            let owner = agents.get(&pid).map(String::as_str).or(parent);
            result.push((pid, owner));
            if let Some(children) = tree.get(&pid) {
                stack.extend(children.iter().map(|child| (*child, owner)));
            }
        }
    }
    result
}

fn mib(bytes: usize) -> f64 {
    (bytes as f64 / 1_048_576.0 * 10.0).round() / 10.0
}

pub fn memory() -> Value {
    let roots = ACTIVE
        .lock()
        .unwrap()
        .iter()
        .map(|(id, run)| (run.pid, id.clone()))
        .collect();
    let mut app = 0;
    let mut runs = HashMap::<&str, usize>::new();
    let mut private = true;
    let mut count = 0;
    let mut cpu = 0;
    for (pid, owner) in partition(children(), std::process::id(), &roots) {
        if let Some((bytes, exact, ticks)) = resident(pid) {
            count += 1;
            private &= exact;
            match owner {
                Some(id) => *runs.entry(id).or_default() += bytes,
                None => {
                    app += bytes;
                    cpu += ticks;
                }
            }
        }
    }
    let runs: HashMap<_, _> = runs
        .into_iter()
        .map(|(id, bytes)| (id, mib(bytes)))
        .collect();
    json!({"app": mib(app), "runs": runs, "processes": count, "private": private, "cpuMs": cpu/10000})
}

#[derive(serde::Deserialize)]
#[serde(deny_unknown_fields)]
struct Request {
    id: String,
    argv: Vec<String>,
    cwd: String,
    env: HashMap<String, String>,
    log: String,
}

/// Only the data directory chosen in desktop settings may host job logs.
/// A previously registered, canonical project root is the only valid
/// exception to the checks/<run> and worktrees/<run> working directories.
#[derive(Clone, Default)]
pub struct Scope {
    root: Option<PathBuf>,
    projects: HashSet<PathBuf>,
}

fn local_directory(path: &Path) -> bool {
    use std::os::windows::fs::MetadataExt;
    use std::path::{Component, Prefix};
    path.is_absolute()
        && matches!(path.components().next(),Some(Component::Prefix(p)) if matches!(p.kind(),Prefix::Disk(_)))
        && path.components().skip(1).all(|part| match part {
            Component::RootDir => true,
            Component::Normal(name) => {
                let s = name.to_string_lossy();
                !s.ends_with(['.', ' ']) && !s.contains(':')
            }
            _ => false,
        })
        && path.ancestors().all(|dir| {
            std::fs::symlink_metadata(dir)
                .is_ok_and(|m| m.is_dir() && m.file_attributes() & 0x400 == 0)
        })
}

impl Scope {
    pub fn set_workspace(&mut self, root: &str) {
        let path = PathBuf::from(root);
        if Some(&path) != self.root.as_ref() {
            self.projects.clear();
            self.root = local_directory(&path).then_some(path);
        }
    }
    pub fn register(&mut self, path: &str) {
        let dir = PathBuf::from(path);
        if dir.is_absolute() && dir.parent().is_some() {
            self.projects.insert(dir);
        }
    }
    pub fn initialize(home: &Path) -> Self {
        let mut scope = Self::default();
        let pointer = home.join("location.json");
        let path = std::fs::symlink_metadata(&pointer)
            .ok()
            .filter(|m| m.len() <= 16384 && m.is_file())
            .and_then(|_| std::fs::read(&pointer).ok())
            .and_then(|data| serde_json::from_slice::<Value>(&data).ok())
            .and_then(|v| v["path"].as_str().map(str::to_owned));
        if let Some(root) = path {
            scope.set_workspace(&root)
        } else if !pointer.exists() {
            scope.set_workspace(&home.to_string_lossy())
        }
        scope
    }
    fn permits(&self, id: &str, cwd: &Path, log: &Path) -> bool {
        let Some(root) = &self.root else { return false };
        if id.len() != 12 || !id.bytes().all(|b| b.is_ascii_hexdigit()) {
            return false;
        }
        let logs = root.join("logs");
        if log.parent() != Some(&logs) || !local_directory(&logs) || !local_directory(cwd) {
            return false;
        }
        let Some(file) = log.file_name().and_then(|s| s.to_str()) else {
            return false;
        };
        let Some(tail) = file.strip_prefix(id) else {
            return false;
        };
        let numeric =
            |s: &str| !s.is_empty() && s.len() <= 3 && s.bytes().all(|b| b.is_ascii_digit());
        let verification = tail
            .strip_prefix('.')
            .and_then(|s| s.strip_suffix(".log"))
            .and_then(|s| s.split_once(".verify-"))
            .is_some_and(|(turn, index)| numeric(turn) && numeric(index));
        (matches!(tail, ".log" | ".register") || verification)
            && (cwd == root.join("checks").join(id)
                || cwd == root.join("worktrees").join(id)
                || self.projects.contains(cwd))
    }
}

struct Run {
    pid: u32,
    job: OwnedHandle,
    stopped: bool,
}

static ACTIVE: LazyLock<Mutex<HashMap<String, Run>>> = LazyLock::new(Default::default);

/// std::process exposes the process handle but closes the primary thread
/// handle. Locate the initial thread only while the new process is suspended.
/// Failure is fatal to startup and the caller kills and waits for the child.
pub fn attach_worker(job: &OwnedHandle, child: &std::process::Child) -> io::Result<()> {
    use windows_sys::Win32::System::{
        Diagnostics::ToolHelp::{Thread32First, Thread32Next, TH32CS_SNAPTHREAD, THREADENTRY32},
        JobObjects::AssignProcessToJobObject,
        Threading::{OpenThread, ResumeThread, THREAD_SUSPEND_RESUME},
    };
    // SAFETY: the process handle stays live until this routine returns.
    // The snapshot and the selected thread handle are owned locally.
    unsafe {
        if AssignProcessToJobObject(job.as_raw_handle(), child.as_raw_handle()) == 0 {
            return Err(io::Error::last_os_error());
        }
        let raw = CreateToolhelp32Snapshot(TH32CS_SNAPTHREAD, 0);
        if raw == INVALID_HANDLE_VALUE {
            return Err(io::Error::last_os_error());
        }
        let snapshot = OwnedHandle::from_raw_handle(raw);
        let mut entry = THREADENTRY32 {
            dwSize: size_of::<THREADENTRY32>() as u32,
            ..Default::default()
        };
        let mut more = Thread32First(snapshot.as_raw_handle(), &mut entry);
        while more != 0 {
            if entry.th32OwnerProcessID == child.id() {
                let thread = OpenThread(THREAD_SUSPEND_RESUME, 0, entry.th32ThreadID);
                if thread.is_null() {
                    return Err(io::Error::last_os_error());
                }
                let owned = OwnedHandle::from_raw_handle(thread);
                if ResumeThread(owned.as_raw_handle()) == u32::MAX {
                    return Err(io::Error::last_os_error());
                }
                return Ok(());
            }
            more = Thread32Next(snapshot.as_raw_handle(), &mut entry);
        }
        Err(io::Error::other("No suspended engine thread"))
    }
}

pub fn job() -> io::Result<OwnedHandle> {
    // SAFETY: the handle is anonymous, non-inheritable and immediately transferred
    // to an OwnedHandle. Closing it also reaps descendants after a shell crash.
    unsafe {
        let handle = CreateJobObjectW(std::ptr::null(), std::ptr::null());
        if handle.is_null() {
            return Err(io::Error::last_os_error());
        }
        let owned = OwnedHandle::from_raw_handle(handle);
        let mut limits = JOBOBJECT_EXTENDED_LIMIT_INFORMATION::default();
        limits.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;
        if SetInformationJobObject(
            handle,
            JobObjectExtendedLimitInformation,
            (&raw const limits).cast(),
            size_of::<JOBOBJECT_EXTENDED_LIMIT_INFORMATION>() as u32,
        ) == 0
        {
            return Err(io::Error::last_os_error());
        }
        Ok(owned)
    }
}

pub fn stop(id: &str) -> Result<(), String> {
    let mut active = ACTIVE.lock().unwrap();
    let run = active.get_mut(id).ok_or("Run is no longer active")?;
    // SAFETY: the lock keeps the job handle alive while terminating the tree.
    if unsafe { TerminateJobObject(run.job.as_raw_handle(), 1) } == 0 {
        return Err(io::Error::last_os_error().to_string());
    }
    run.stopped = true;
    Ok(())
}

pub fn shutdown() {
    // KILL_ON_JOB_CLOSE also applies when the shell shuts down normally.
    ACTIVE.lock().unwrap().clear();
}

/// Coalesce only while data is arriving. Once quiet the worker sleeps in recv.
/// The disk log is complete even when a burst exceeds the live event limit.
fn stream(rx: mpsc::Receiver<Vec<u8>>, emit: impl Fn(String, usize, usize, usize)) {
    const MAX: usize = 32 * 1024;
    let mut bytes = Vec::with_capacity(MAX * 2);
    let mut offset = 0;
    let mut sequence = 0;
    while let Ok(first) = rx.recv() {
        let deadline = Instant::now() + Duration::from_millis(75);
        bytes.extend(first);
        while bytes.len() < MAX {
            let Ok(chunk) = rx.recv_timeout(deadline.saturating_duration_since(Instant::now()))
            else {
                break;
            };
            bytes.extend(chunk);
        }
        let n = match std::str::from_utf8(&bytes) {
            Err(e) if e.error_len().is_none() => e.valid_up_to(),
            _ => bytes.len(),
        };
        if n > 0 {
            emit(
                String::from_utf8_lossy(&bytes[..n]).into_owned(),
                offset,
                offset + n,
                sequence,
            );
            bytes.drain(..n);
            offset += n;
            sequence += 1;
        }
    }
    if !bytes.is_empty() {
        emit(
            String::from_utf8_lossy(&bytes).into_owned(),
            offset,
            offset + bytes.len(),
            sequence,
        );
    }
}

fn drain(
    mut reader: impl Read,
    mut writer: impl Write,
    mut log: File,
    tx: mpsc::SyncSender<Vec<u8>>,
) -> io::Result<()> {
    let mut buf = [0_u8; 8192];
    let mut cursor = Vec::new();
    let mut replied = false;
    loop {
        let n = match reader.read(&mut buf) {
            Ok(0) => break,
            Ok(n) => n,
            Err(e) if e.kind() == io::ErrorKind::BrokenPipe => break,
            Err(e) if e.kind() == io::ErrorKind::Interrupted => continue,
            Err(e) => return Err(e),
        };
        // ConPTY with INHERIT_CURSOR asks its terminal host for a position.
        // Answer only the initial device-status query, never an agent prompt.
        if !replied {
            cursor.extend_from_slice(&buf[..n]);
            if cursor.windows(4).any(|w| w == b"\x1b[6n") {
                let _ = writer.write_all(b"\x1b[1;1R");
                replied = true;
            }
            if cursor.len() > 3 {
                cursor.drain(..cursor.len() - 3);
            }
        }
        log.write_all(&buf[..n])?;
        let _ = tx.send(buf[..n].to_vec());
    }
    log.flush()
}

pub fn start(
    scope: &Scope,
    spec: Value,
    emit: impl Fn(&str, Value) + Send + Sync + 'static,
) -> Result<(), String> {
    let Request {
        id,
        argv,
        cwd,
        env,
        log,
    } = serde_json::from_value(spec).map_err(|e| e.to_string())?;
    let exe = Path::new(argv.first().ok_or("Missing executable")?);
    if !scope.permits(&id, Path::new(&cwd), Path::new(&log))
        || !exe.is_absolute()
        || !exe
            .extension()
            .is_some_and(|ext| ext.eq_ignore_ascii_case("exe"))
        || !Path::new(&cwd).is_absolute()
        || !Path::new(&log).is_absolute()
        || argv.iter().any(|s| s.contains('\0'))
        || env
            .iter()
            .any(|(k, v)| k.is_empty() || k.contains(['=', '\0']) || v.contains('\0'))
    {
        return Err("Invalid terminal command, working directory, environment or log path".into());
    }
    if !exe.is_file() {
        return Err(format!("Executable no longer exists: {}", exe.display()));
    }
    let mut active = ACTIVE.lock().unwrap();
    if active.contains_key(&id) {
        return Err("Run already active".into());
    }
    let log = File::create_new(log).map_err(|e| format!("Cannot create run log: {e}"))?;
    let job = job().map_err(|e| format!("Cannot create process group: {e}"))?;
    let (console, child, reader, writer) = console::spawn(&argv, &cwd, &env, &job)
        .map_err(|e| format!("Cannot launch supervised worker: {e}"))?;
    let pid = child.pid;
    active.insert(
        id.clone(),
        Run {
            pid,
            job,
            stopped: false,
        },
    );
    drop(active);

    let emit = Arc::new(emit);
    let (tx, rx) = mpsc::sync_channel(4);
    let events = {
        let emit = emit.clone();
        let id = id.clone();
        thread::spawn(move || {
            stream(rx, |text, offset, end, sequence| {
                emit(
                    "pty.output",
                    json!({"id":id, "text":text, "offset":offset,"end":end,"sequence":sequence}),
                )
            })
        })
    };
    let output = {
        let id = id.clone();
        thread::spawn(move || {
            let result = drain(reader, writer, log, tx);
            if result.is_err() {
                let _ = stop(&id);
            }
            result
        })
    };
    thread::spawn(move || {
        let status = child.wait();
        let stopped = ACTIVE
            .lock()
            .unwrap()
            .remove(&id)
            .is_none_or(|run| run.stopped);
        // Closing ConPTY signals EOF. Keep draining on another thread until then.
        drop(console);
        let log = output
            .join()
            .unwrap_or_else(|_| Err(io::Error::other("Output stream failed")));
        let _ = events.join();
        let (code, error) = match (status, log) {
            (Ok(status), Ok(())) => (status as i64, String::new()),
            (Err(err), _) | (_, Err(err)) => (-1, err.to_string()),
        };
        emit(
            "pty.exit",
            json!({"id":id, "code":code, "error":error, "stopped":stopped && error.is_empty()}),
        );
    });
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn counts_only_the_app_and_its_descendants_once() {
        let tree = HashMap::from([
            (1, vec![2, 3]),
            (2, vec![4, 5]),
            (4, vec![6]),
            (5, vec![7]),
            (6, vec![2]),
        ]);
        let owners = HashMap::from([(4, "run".into())]);
        let mut pids = partition(tree, 2, &owners);
        pids.sort();
        assert_eq!(
            pids,
            [
                (2, None),
                (4, Some("run")),
                (5, None),
                (6, Some("run")),
                (7, None)
            ]
        );
    }

    #[test]
    fn reads_the_current_process() {
        assert!(memory()["app"].as_f64().unwrap() > 0.0);
    }

    #[test]
    fn only_approved_cwd_and_run_log_are_accepted() {
        let id = "00000000dede";
        let root = std::env::temp_dir().join(format!("scope-test-{}", std::process::id()));
        let logs = root.join("logs");
        let cwd = root.join("worktrees").join(id);
        std::fs::create_dir_all(&cwd).unwrap();
        std::fs::create_dir(&logs).unwrap();
        let mut scope = Scope::default();
        scope.set_workspace(root.to_str().unwrap());
        let valid = logs.join(format!("{id}.log"));
        assert!(scope.permits(id, &cwd, &valid));
        assert!(scope.permits(id, &cwd, &logs.join(format!("{id}.1.verify-0.log"))));
        assert!(!scope.permits(id, &cwd, &logs.join(format!("{id}.log:stream"))));
        assert!(!scope.permits(id, &cwd, &logs.join("other.log")));
        assert!(!scope.permits(id, &cwd, &root.join(format!("{id}.log"))));
        assert!(!scope.permits(id, &root, &valid));
        assert!(!scope.permits(id, &cwd.join(".."), &valid));
        std::fs::remove_dir_all(root).unwrap();
    }

    #[test]
    fn terminal_burst_offsets_are_contiguous() {
        let data = "a🧠".repeat(35000).into_bytes();
        let (tx, rx) = mpsc::channel();
        for chunk in data.chunks(7931) {
            tx.send(chunk.to_vec()).unwrap();
        }
        drop(tx);
        let seen = Mutex::new((String::new(), 0));
        stream(rx, |text, begin, end, seq| {
            let mut received = seen.lock().unwrap();
            assert_eq!(received.0.len(), begin);
            assert_eq!(received.1, seq);
            received.0.push_str(&text);
            received.1 += 1;
            assert_eq!(received.0.len(), end);
        });
        assert_eq!(seen.into_inner().unwrap().0.as_bytes(), data);
    }

    fn fake(name: &str, script: &str) -> (String, std::path::PathBuf, mpsc::Receiver<Value>) {
        let id = format!(
            "{:012x}",
            std::process::id() as u64 * 2 + u64::from(name == "stop")
        );
        let cwd = std::env::temp_dir().join(format!("pty-{name}-{id}"));
        std::fs::create_dir(&cwd).unwrap();
        std::fs::create_dir(cwd.join("logs")).unwrap();
        let mut scope = Scope::default();
        scope.set_workspace(cwd.to_str().unwrap());
        scope.register(cwd.to_str().unwrap());
        std::fs::write(cwd.join("fake.cmd"), script).unwrap();
        let (tx, rx) = mpsc::channel();
        start(
            &scope,
            json!({
                "id": id, "cwd": cwd, "log": cwd.join("logs").join(format!("{id}.log")),
                "env": {"CI":"sample text"},
                "argv": [std::env::var("ComSpec").unwrap(), "/d", "/c", "fake.cmd"]
            }),
            move |_, payload| {
                let _ = tx.send(payload);
            },
        )
        .unwrap();
        (id, cwd, rx)
    }

    #[test]
    fn streams_to_disk_and_preserves_cli_failure() {
        let (id, cwd, events) = fake("failure", "@echo %CI%\r\n@exit /b 17\r\n");
        let mut output = String::new();
        loop {
            let event = events.recv_timeout(Duration::from_secs(10)).unwrap();
            if let Some(text) = event["text"].as_str() {
                output.push_str(text);
            } else {
                assert_eq!(event["code"], 17);
                assert_eq!(event["stopped"], false);
                break;
            }
        }
        assert!(output.contains("sample text"), "{output:?}");
        assert_eq!(
            output,
            std::fs::read_to_string(cwd.join("logs").join(format!("{id}.log"))).unwrap()
        );
        std::fs::remove_dir_all(cwd).unwrap();
    }

    #[test]
    fn stop_reaps_a_running_grandchild() {
        use windows_sys::Win32::{
            Foundation::WAIT_OBJECT_0,
            System::Threading::{WaitForSingleObject, PROCESS_SYNCHRONIZE},
        };

        // ConPTY can insert a title or cursor escape sequence anywhere in a
        // line. Publish the PID atomically in this test's private directory.
        let (id, cwd, events) = fake(
            "stop",
            concat!(
                "@python.exe -I -S -c \"import os,time; ",
                "f=open('child.tmp','x'); f.write(str(os.getpid())); f.close(); ",
                "os.rename('child.tmp','child.pid'); time.sleep(60)\"\r\n"
            ),
        );
        let pid_path = cwd.join("child.pid");
        let mut output = String::new();
        let deadline = Instant::now() + Duration::from_secs(30);
        let child = loop {
            if let Ok(pid) = std::fs::read_to_string(&pid_path) {
                break pid.parse::<u32>().expect("invalid child PID");
            }
            assert!(
                Instant::now() < deadline,
                "Waiting for child PID: {output:?}"
            );
            match events.recv_timeout(Duration::from_millis(50)) {
                Ok(event) => output.push_str(event["text"].as_str().unwrap_or_else(|| {
                    panic!("Child exited before announcing PID: {event}, output: {output:?}")
                })),
                Err(mpsc::RecvTimeoutError::Timeout) => continue,
                Err(err) => panic!("Waiting for child PID: {err}, output: {output:?}"),
            }
        };
        assert!(memory()["runs"][&id].as_f64().unwrap() > 0.0);
        assert!(resident(child).is_some());
        // Retain the exact child so a later PID reuse cannot affect this assertion.
        // SAFETY: OpenProcess returns a fresh handle, owned here on success.
        let process = unsafe {
            let handle = OpenProcess(PROCESS_SYNCHRONIZE, 0, child);
            assert!(!handle.is_null(), "{}", io::Error::last_os_error());
            OwnedHandle::from_raw_handle(handle)
        };
        stop(&id).unwrap();
        loop {
            let event = events.recv_timeout(Duration::from_secs(10)).unwrap();
            if event.get("code").is_some() {
                assert_eq!(event["stopped"], true);
                break;
            }
        }
        // Windows can finish tearing down the parent before its descendant.
        // SAFETY: the synchronization handle stays owned through the bounded wait.
        assert_eq!(
            unsafe { WaitForSingleObject(process.as_raw_handle(), 3000) },
            WAIT_OBJECT_0,
            "grandchild did not exit after Stop"
        );
        std::fs::remove_dir_all(cwd).unwrap();
    }
}
