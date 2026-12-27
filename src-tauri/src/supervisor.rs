//! Windows process supervision. Capture a snapshot on demand, never on a timer.
use portable_pty::{native_pty_system, CommandBuilder, PtySize};
use serde_json::{json, Value};
use std::{
    collections::{HashMap, HashSet},
    fs::File,
    io::{self, Read, Write},
    mem::size_of,
    os::windows::io::{AsRawHandle, FromRawHandle, OwnedHandle},
    path::Path,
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
            AssignProcessToJobObject, CreateJobObjectW, JobObjectExtendedLimitInformation,
            SetInformationJobObject, TerminateJobObject, JOBOBJECT_EXTENDED_LIMIT_INFORMATION,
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

struct Run {
    pid: u32,
    job: OwnedHandle,
    stopped: bool,
}

static ACTIVE: LazyLock<Mutex<HashMap<String, Run>>> = LazyLock::new(Default::default);

fn job() -> io::Result<OwnedHandle> {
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
fn stream(rx: mpsc::Receiver<Vec<u8>>, emit: impl Fn(String)) {
    const MAX: usize = 32 * 1024;
    let mut bytes = Vec::with_capacity(MAX * 2);
    while let Ok(first) = rx.recv() {
        let deadline = Instant::now() + Duration::from_millis(75);
        bytes.extend(first);
        while Instant::now() < deadline {
            let Ok(chunk) = rx.recv_timeout(deadline.saturating_duration_since(Instant::now()))
            else {
                break;
            };
            bytes.extend(chunk);
            if bytes.len() > MAX * 2 {
                bytes.drain(..bytes.len() - MAX);
            }
        }
        if bytes.len() > MAX {
            bytes.drain(..bytes.len() - MAX);
        }
        // Hold incomplete UTF-8 sequences at read boundaries for the next event.
        let n = match std::str::from_utf8(&bytes) {
            Err(e) if e.error_len().is_none() => e.valid_up_to(),
            _ => bytes.len(),
        };
        if n > 0 {
            emit(String::from_utf8_lossy(&bytes[..n]).into_owned());
            bytes.drain(..n);
        }
    }
    if !bytes.is_empty() {
        emit(String::from_utf8_lossy(&bytes).into_owned());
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
    if id.is_empty()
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
    // portable-pty silently chooses USERPROFILE if the requested cwd is
    // missing. Refuse to launch if a worktree has already been removed.
    if !Path::new(&cwd).is_dir() {
        return Err(format!("Working directory no longer exists: {cwd}"));
    }
    let mut cmd = CommandBuilder::new(exe);
    cmd.env_remove("ORCHESTRATOR_MCP_TOKEN");
    cmd.args(&argv[1..]);
    cmd.cwd(cwd);
    for (key, value) in env {
        cmd.env(key, value);
    }
    let mut active = ACTIVE.lock().unwrap();
    if active.contains_key(&id) {
        return Err("Run already active".into());
    }
    let log = File::create_new(log).map_err(|e| format!("Cannot create run log: {e}"))?;
    let job = job().map_err(|e| format!("Cannot create process group: {e}"))?;
    let pair = native_pty_system()
        .openpty(PtySize {
            rows: 40,
            cols: 160,
            pixel_width: 0,
            pixel_height: 0,
        })
        .map_err(|e| e.to_string())?;
    let reader = pair.master.try_clone_reader().map_err(|e| e.to_string())?;
    let writer = pair.master.take_writer().map_err(|e| e.to_string())?;
    let mut child = pair.slave.spawn_command(cmd).map_err(|e| e.to_string())?;
    // SAFETY: child owns its process handle and is still alive in this scope.
    let attached = child.as_raw_handle().is_some_and(|handle| unsafe {
        AssignProcessToJobObject(job.as_raw_handle(), handle) != 0
    });
    if !attached && !matches!(child.try_wait(), Ok(Some(_))) {
        let err = io::Error::last_os_error();
        let _ = child.kill();
        return Err(format!("Cannot supervise child process: {err}"));
    }
    let pid = child.process_id().ok_or("No agent process ID")?;
    active.insert(
        id.clone(),
        Run {
            pid,
            job,
            stopped: false,
        },
    );
    drop(active);
    drop(pair.slave);
    let emit = Arc::new(emit);
    let (tx, rx) = mpsc::sync_channel(4);
    let events = {
        let emit = emit.clone();
        let id = id.clone();
        thread::spawn(move || stream(rx, |text| emit("pty.output", json!({"id":id, "text":text}))))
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
        drop(pair.master);
        let log = output
            .join()
            .unwrap_or_else(|_| Err(io::Error::other("Output stream failed")));
        let _ = events.join();
        let (code, error) = match (status, log) {
            (Ok(status), Ok(())) => (status.exit_code() as i64, String::new()),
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

    fn fake(name: &str, script: &str) -> (String, std::path::PathBuf, mpsc::Receiver<Value>) {
        let id = format!("pty-{name}-{}", std::process::id());
        let cwd = std::env::temp_dir().join(&id);
        std::fs::create_dir(&cwd).unwrap();
        std::fs::write(cwd.join("fake.cmd"), script).unwrap();
        let (tx, rx) = mpsc::channel();
        start(
            json!({
                "id": id, "cwd": cwd, "log": cwd.join("run.log"),
                "env": {"FAKE_PROMPT":"sample text"},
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
        let (_, cwd, events) = fake("failure", "@echo %FAKE_PROMPT%\r\n@exit /b 17\r\n");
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
            std::fs::read_to_string(cwd.join("run.log")).unwrap()
        );
        std::fs::remove_dir_all(cwd).unwrap();
    }

    #[test]
    fn stop_reaps_a_running_grandchild() {
        use windows_sys::Win32::{
            Foundation::WAIT_OBJECT_0,
            System::Threading::{WaitForSingleObject, PROCESS_SYNCHRONIZE},
        };

        // Use the existing Python build prerequisite. A PowerShell console host
        // may wait for terminal initialization on a headless Windows runner.
        let (id, cwd, events) = fake(
            "stop",
            "@python.exe -I -S -u -c \"import os,time; print('CHILD:',os.getpid(),':',sep=''); time.sleep(60)\"\r\n",
        );
        let mut output = String::new();
        let deadline = Instant::now() + Duration::from_secs(30);
        let child = loop {
            let event = events
                .recv_timeout(deadline.saturating_duration_since(Instant::now()))
                .unwrap_or_else(|e| panic!("Waiting for child PID: {e}, output: {output:?}"));
            output.push_str(event["text"].as_str().unwrap_or_else(|| {
                panic!("Child exited before announcing PID: {event}, output: {output:?}")
            }));
            if let Some((_, rest)) = output.split_once("CHILD:") {
                if let Some((pid, _)) = rest.split_once(':') {
                    break pid.parse::<u32>().unwrap();
                }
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
