//! Windows ConPTY with explicit argument quoting and a private Job object.
//! The child is created suspended inside the job, so there is no interval
//! in which a newly launched CLI can create unsupervised descendants.
use std::{
    collections::{BTreeMap, HashMap},
    fs::File,
    io,
    mem::size_of,
    os::windows::io::{AsRawHandle, FromRawHandle, OwnedHandle},
    ptr::{null, null_mut},
};
use windows_sys::Win32::{
    Foundation::{INVALID_HANDLE_VALUE, WAIT_OBJECT_0},
    System::{
        Console::{ClosePseudoConsole, CreatePseudoConsole, COORD, HPCON},
        Pipes::CreatePipe,
        Threading::*,
    },
};

pub struct Console(HPCON);
impl Drop for Console {
    fn drop(&mut self) {
        // SAFETY: this is the unique owner of a successfully opened pseudoconsole.
        unsafe {
            ClosePseudoConsole(self.0);
        }
    }
}

pub struct Child {
    pub pid: u32,
    handle: OwnedHandle,
}

impl Child {
    pub fn wait(&self) -> io::Result<u32> {
        let mut code = 0;
        // SAFETY: handle and exit-code slot remain live throughout these calls.
        unsafe {
            if WaitForSingleObject(self.handle.as_raw_handle(), INFINITE) != WAIT_OBJECT_0
                || GetExitCodeProcess(self.handle.as_raw_handle(), &mut code) == 0
            {
                return Err(io::Error::last_os_error());
            }
        }
        Ok(code)
    }
}

fn pipe() -> io::Result<(File, File)> {
    let (mut read, mut write) = (null_mut(), null_mut());
    // SAFETY: non-inheritable anonymous handles, each transferred once into File.
    unsafe {
        if CreatePipe(&mut read, &mut write, null(), 0) == 0 {
            return Err(io::Error::last_os_error());
        }
        Ok((File::from_raw_handle(read), File::from_raw_handle(write)))
    }
}

// Inverse of Windows CommandLineToArgvW for executable arguments (not shell syntax).
fn quote(value: &str) -> String {
    if !value.is_empty() && !value.contains([' ', '\t', '\n', '\r', '"']) {
        return value.to_owned();
    }
    let mut out = String::from("\"");
    let mut slashes = 0;
    for ch in value.chars() {
        if ch == '\\' {
            slashes += 1;
            continue;
        }
        let count = if ch == '"' { slashes * 2 + 1 } else { slashes };
        out.extend(std::iter::repeat_n('\\', count));
        out.push(ch);
        slashes = 0;
    }
    out.extend(std::iter::repeat_n('\\', slashes * 2));
    out.push('"');
    out
}

const COMMON: &[&str] = &[
    "SYSTEMROOT",
    "WINDIR",
    "SYSTEMDRIVE",
    "COMSPEC",
    "USERPROFILE",
    "HOMEDRIVE",
    "HOMEPATH",
    "HOME",
    "LOCALAPPDATA",
    "APPDATA",
    "PROGRAMDATA",
    "PROGRAMFILES",
    "PROGRAMFILES(X86)",
    "PROGRAMW6432",
    "COMMONPROGRAMFILES",
    "COMMONPROGRAMFILES(X86)",
    "PUBLIC",
    "TEMP",
    "TMP",
    "OS",
    "USERNAME",
    "COMPUTERNAME",
    "USERDOMAIN",
    "PATHEXT",
    "PATH",
    "PROCESSOR_ARCHITECTURE",
    "NUMBER_OF_PROCESSORS",
    "LANG",
    "LC_ALL",
    "TZ",
    "TERM",
    "NO_COLOR",
    "FORCE_COLOR",
    "CARGO_HOME",
    "RUSTUP_HOME",
];
pub fn base_env() -> BTreeMap<String, String> {
    std::env::vars_os()
        .filter_map(|(k, v)| {
            let key = k.into_string().ok()?.to_ascii_uppercase();
            if !COMMON.contains(&key.as_str()) {
                return None;
            }
            Some((key, v.into_string().ok()?))
        })
        .collect()
}

fn environment(overrides: &HashMap<String, String>, executable: &str) -> io::Result<Vec<u16>> {
    let mut env = base_env();
    for (exe, key) in [
        ("codex.exe", "CODEX_HOME"),
        ("claude.exe", "CLAUDE_CONFIG_DIR"),
    ] {
        if executable.eq_ignore_ascii_case(exe) {
            if let Ok(home) = std::env::var(key) {
                env.insert(key.into(), home);
            }
        }
    }
    for (name, value) in overrides {
        let key = name.to_ascii_uppercase();
        if key.starts_with("ORCHESTRATOR_MCP_") {
            continue;
        }
        let allowed = match key.as_str() {
            "LANG" | "LC_ALL" | "TZ" | "TERM" | "NO_COLOR" | "FORCE_COLOR" | "CI" => true,
            "ELECTRON_RUN_AS_NODE" | "T3CODE_DESKTOP_CLI_LAUNCHER" => {
                executable.eq_ignore_ascii_case("T3 Code (Beta).exe") && value == "1"
            }
            "T3CODE_HOME" => executable.eq_ignore_ascii_case("T3 Code (Beta).exe"),
            _ => false,
        };
        if !allowed || value.contains('\0') || value.len() > 4096 {
            return Err(io::Error::new(
                io::ErrorKind::InvalidInput,
                "Blocked environment override",
            ));
        }
        env.insert(key, value.clone());
    }
    env.retain(|k, _| !k.starts_with("ORCHESTRATOR_MCP_"));
    let mut block = Vec::new();
    for (k, v) in env {
        block.extend(format!("{k}={v}\0").encode_utf16());
    }
    block.push(0);
    Ok(block)
}

fn wide(s: &str) -> Vec<u16> {
    s.encode_utf16().chain(Some(0)).collect()
}

pub fn spawn(
    argv: &[String],
    cwd: &str,
    env: &HashMap<String, String>,
    job: &OwnedHandle,
) -> io::Result<(Console, Child, File, File)> {
    let app = wide(&argv[0]);
    let name = std::path::Path::new(&argv[0])
        .file_name()
        .and_then(|x| x.to_str())
        .unwrap_or("");
    let mut line = wide(&argv.iter().map(|s| quote(s)).collect::<Vec<_>>().join(" "));
    if line.len() > 32767 {
        return Err(io::Error::new(
            io::ErrorKind::InvalidInput,
            "Command too long for Windows",
        ));
    }
    let cwd = wide(cwd);
    let block = environment(env, name)?;
    let (input, writer) = pipe()?;
    let (reader, output) = pipe()?;
    // SAFETY: the console consumes its own references to the pipe endpoints.
    // All borrowed buffers and the attribute list storage remain valid until
    // CreateProcessW returns. The child never inherits unrelated handles.
    unsafe {
        let mut handle = 0;
        let hr = CreatePseudoConsole(
            COORD { X: 160, Y: 40 },
            input.as_raw_handle(),
            output.as_raw_handle(),
            0,
            &mut handle,
        );
        if hr < 0 {
            return Err(io::Error::other(format!(
                "Cannot open Windows terminal ({hr:#x})"
            )));
        }
        let console = Console(handle);
        drop(input);
        drop(output);
        let mut size = 0;
        InitializeProcThreadAttributeList(null_mut(), 2, 0, &mut size);
        if size == 0 || size > 65536 {
            return Err(io::Error::last_os_error());
        }
        let mut storage = vec![0usize; size.div_ceil(size_of::<usize>())];
        let list = storage.as_mut_ptr().cast();
        if InitializeProcThreadAttributeList(list, 2, 0, &mut size) == 0 {
            return Err(io::Error::last_os_error());
        }
        let jobs = [job.as_raw_handle()];
        let mut startup = STARTUPINFOEXW::default();
        startup.StartupInfo.cb = size_of::<STARTUPINFOEXW>() as u32;
        // Keep console children attached to ConPTY even when the desktop
        // itself has redirected standard handles, e.g. in CI or diagnostics.
        startup.StartupInfo.dwFlags = STARTF_USESTDHANDLES;
        startup.StartupInfo.hStdInput = INVALID_HANDLE_VALUE;
        startup.StartupInfo.hStdOutput = INVALID_HANDLE_VALUE;
        startup.StartupInfo.hStdError = INVALID_HANDLE_VALUE;
        startup.lpAttributeList = list;
        let mut proc = PROCESS_INFORMATION::default();
        let ok = UpdateProcThreadAttribute(
            list,
            0,
            PROC_THREAD_ATTRIBUTE_PSEUDOCONSOLE as usize,
            handle as *const _,
            size_of::<HPCON>(),
            null_mut(),
            null(),
        ) != 0
            && UpdateProcThreadAttribute(
                list,
                0,
                PROC_THREAD_ATTRIBUTE_JOB_LIST as usize,
                jobs.as_ptr().cast(),
                size_of_val(&jobs),
                null_mut(),
                null(),
            ) != 0
            && CreateProcessW(
                app.as_ptr(),
                line.as_mut_ptr(),
                null(),
                null(),
                0,
                CREATE_SUSPENDED | EXTENDED_STARTUPINFO_PRESENT | CREATE_UNICODE_ENVIRONMENT,
                block.as_ptr().cast(),
                cwd.as_ptr(),
                &startup.StartupInfo,
                &mut proc,
            ) != 0;
        let err = io::Error::last_os_error();
        DeleteProcThreadAttributeList(list);
        if !ok {
            return Err(err);
        }
        let primary = OwnedHandle::from_raw_handle(proc.hThread);
        let child = Child {
            pid: proc.dwProcessId,
            handle: OwnedHandle::from_raw_handle(proc.hProcess),
        };
        if ResumeThread(primary.as_raw_handle()) == u32::MAX {
            let err = io::Error::last_os_error();
            TerminateProcess(child.handle.as_raw_handle(), 1);
            return Err(err);
        }
        Ok((console, child, reader, writer))
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn quotes_arguments_without_shell_parsing() {
        assert_eq!(quote(""), "\"\"");
        assert_eq!(quote("prompt \"hello\""), "\"prompt \\\"hello\\\"\"");
        assert_eq!(quote("two words\\"), "\"two words\\\\\"");
        assert_eq!(quote("--key=value"), "--key=value");
    }
    #[test]
    fn private_environment_after_overrides() {
        let values = HashMap::from([
            ("Orchestrator_MCP_Token".into(), "do-not-inherit".into()),
            ("CI".into(), "true".into()),
        ]);
        let block = String::from_utf16(&environment(&values, "worker.exe").unwrap()).unwrap();
        assert!(!block.contains("do-not-inherit"));
        assert!(block.contains("CI=true\0"));
        for key in [
            "PATH",
            "AWS_SECRET_ACCESS_KEY",
            "ELECTRON_RUN_AS_NODE",
            "Node_Options",
        ] {
            assert!(environment(&HashMap::from([(key.into(), "1".into())]), "worker.exe").is_err());
        }
    }
}
