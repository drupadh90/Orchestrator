"""Discover CLI executables without running a shell or inferring credentials."""

import os
import re
import shlex
import shutil
import subprocess
import tempfile
import time
import threading
from pathlib import Path

from engine import registry
from engine.cli_policy import POLICY

# Deliberately exclude credential and runtime injection variables.
BASE_ENV = frozenset(("PATH PATHEXT SYSTEMROOT WINDIR COMSPEC TEMP TMP USERPROFILE HOME "
                      "APPDATA LOCALAPPDATA PROGRAMFILES PROGRAMFILES(X86) PROGRAMDATA "
                      "HOMEDRIVE HOMEPATH USERNAME USERDOMAIN ALLUSERSPROFILE LANG LC_ALL "
                      "SYSTEMDRIVE PROCESSOR_ARCHITECTURE NUMBER_OF_PROCESSORS").split())


def cli_environment(extra=None, tool=""):
    allowed = BASE_ENV | {"CI", "TERM", "TZ", "NO_COLOR", "FORCE_COLOR"}
    if tool == "codex":
        allowed |= {"CODEX_HOME"}
    elif tool == "claude":
        allowed |= {"CLAUDE_CONFIG_DIR"}
    env = {k: v for k, v in os.environ.items() if k.upper() in allowed}
    for name, value in (extra or {}).items():
        if name.upper() in {"CI", "TERM", "TZ", "NO_COLOR", "FORCE_COLOR", "LANG", "LC_ALL"}:
            env[name] = value
    return env


def _model(value):
    if not isinstance(value, str) or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9@.:/~+_-]{0,255}", value):
        raise ValueError("Supply a model identifier without flags or configuration")
    return value


def check_flags(args):
    for value in args:
        compact = re.sub(r"""[\s'"_]+""", "", value.casefold()).replace("-", "")
        if (value.casefold().startswith(("-y", "-Y", "/y", "-f=")) or
                (value.startswith(("-", "/")) and compact.startswith((
                    "dangerously", "allowdangerously", "yolo", "skippermissions", "autoapprove",
                    "approveall", "allowall", "trustall", "skipconfirmations", "yes", "fullauto",
                    "force", "allowedtools", "permissionmode", "noapproval", "acceptall",
                    "autoconfirm", "askforapproval", "disableapproval", "unsafely"))) or
                any(v in compact for v in ("dangerfullaccess", "bypasspermissions",
                                            "approvalpolicy=never", "approvallimit=never", "=yolo"))):
            raise ValueError("Remove flags that bypass sandbox or permission checks")
        if value.casefold() in ("-f", "-a", "--config-file"):
            raise ValueError("This command option requires a reviewed adapter")



def locations(tool):
    # Named directories only. Never search project roots or recurse into disks.
    home = Path.home()
    yield home / ".local/bin"
    yield home / ".cargo/bin"
    yield home / ".t3/bin"
    for key in ("PIPX_BIN_DIR", "UV_TOOL_BIN_DIR", "NPM_CONFIG_PREFIX"):
        if os.getenv(key):
            yield Path(os.environ[key])
    if os.name == "nt":
        if os.getenv("APPDATA"):
            yield Path(os.environ["APPDATA"]) / "npm"
        for key in ("LOCALAPPDATA", "ProgramFiles", "ProgramFiles(x86)"):
            if os.getenv(key):
                root = Path(os.environ[key])
                for base in (root, root / "Programs"):
                    yield base / tool
                    yield base / tool / "bin"
                if tool == "codex":
                    yield root / "Programs/OpenAI/Codex/bin"


def locate(name):
    path = executable(name)
    if path or os.path.dirname(name):
        return path
    for folder in locations(name):
        if folder.is_absolute():
            match = shutil.which(str(folder / name))
            if match:
                return match
    return None


def executable(name: str) -> str | None:
    """Resolve only absolute PATH entries, never a file in the selected project."""
    if os.path.isabs(name):
        return shutil.which(name)
    if os.path.dirname(name):
        return None
    for directory in os.get_exec_path():
        directory = directory.strip('"')
        if os.path.isabs(directory):
            match = shutil.which(os.path.join(directory, name))
            if match:
                return match
    return None


def validate(template: str, protocol=False, agent_id=None) -> list[str]:
    """Parse trusted local configuration, with no variable or shell expansion."""
    if not isinstance(template, str) or any(c in template for c in "\0\r\n"):
        raise ValueError("Enter one line containing a command and {prompt}")
    lexer = shlex.shlex(template, posix=True)
    lexer.whitespace_split = True
    lexer.commenters = ""
    if os.name == "nt":
        lexer.escape = ""  # Preserve C:\ paths, including quoted paths.
    parts = list(lexer)
    placeholder = re.compile(r"\{[a-zA-Z_]\w*\}")
    if not parts or not parts[0] or placeholder.search(parts[0]):
        raise ValueError("Start with an executable name or its absolute path")
    if parts.count("{prompt}") != int(not protocol):
        raise ValueError("Use {prompt} exactly once as a separate argument")
    for arg in parts[1:]:
        if placeholder.search(arg) and arg not in ("{prompt}", "{cwd}", "{model}"):
            raise ValueError("Only separate {prompt}, {model} and {cwd} placeholders are supported")
        if arg in ("|", "&&", ";", "||", "&", "<", ">", ">>"):
            raise ValueError("Shell operators are unsupported. Use the executable directly")
        if arg.lower().startswith(("--dangerously-", "--yolo", "--skip-permissions", "--auto-approve", "--approve-all", "--allow-all", "--trust-all", "--skip-confirmations")) or (
            arg.rsplit("=", 1)[-1].lower() in ("danger-full-access", "bypasspermissions", "yolo")
        ):
            raise ValueError("Remove flags that bypass sandbox or permission checks")
    check_flags(parts[1:])
    executable_name = Path(parts[0].replace("\\", "/").rstrip(" .")).stem.lower()
    for key, (approved, _, _, _, registration) in POLICY.items():
        if key == agent_id or executable_name == approved.split()[0]:
            if parts not in [line.split() for line in (approved, registration) if line]:
                raise ValueError(f"Use the reviewed {key} command template. Reset to the built-in command.")
    if executable_name in {
        "cmd", "command", "powershell", "pwsh", "wsl", "sh", "bash", "zsh", "dash", "fish",
    }:
        raise ValueError("Use a direct executable instead of a command shell")
    for prev, arg in zip(parts, parts[1:]):
        if prev in ("-c", "-e", "--eval", "--command") and arg in ("{prompt}", "{cwd}", "{model}"):
            raise ValueError("Placeholders cannot supply code to an interpreter")
    return parts


def resolve(template: str) -> str | None:
    """Resolve a command for display without invoking or expanding it."""
    return locate(validate(template)[0])


def _windows_launcher(path: Path) -> list[str]:
    """Bypass npm's batch wrapper so cmd.exe never sees any prompt text."""
    if path.suffix.lower() == ".exe":
        return [str(path)]
    if path.suffix.lower() == ".cmd":
        # npm's cmd-shim emits a final "%_prog%" "%dp0%\node_modules\..." %*
        # line. Do not attempt to interpret arbitrary batch syntax or variables.
        with path.open("rb") as file:
            shim = file.read(16384).decode("utf-8", "replace").rstrip()
        match = re.search(r'"%_prog%"\s+"%dp0%\\(node_modules\\[^"%\r\n]+)"\s+%\*$', shim, re.I)
        if match and 'set "_prog=node"' in shim.lower():
            script = path.parent / match[1]
            if script.is_file() and ".." not in script.parts:
                local = path.with_name("node.exe")
                node = str(local) if local.is_file() else executable("node.exe")
                if node and Path(node).suffix.lower() == ".exe":
                    return [node, str(script)]
                raise ValueError("Install Node.js to run this npm command")
    raise ValueError("Use a native .exe or a standard npm shim. For scripts, specify the interpreter and script path")


def argv(template: str, prompt: str, cwd: str, model="", protocol=False, *, managed_path=None, checked_files=None) -> list[str]:
    """Return direct process arguments, keeping even multiline prompts atomic."""
    parts = validate(template, protocol)
    if managed_path:
        from engine.managed import check_managed
        path = check_managed(Path(managed_path), parts[0])
    elif checked_files:
        path = checked_files[0][0]
        if locate(parts[0]) != path or executable_stamp(path) != checked_files:
            raise ValueError("The agent executable changed. Rescan and reconnect.")
    else:
        path = locate(parts[0])
    if not path:
        raise ValueError(f"Cannot find {parts[0]} on PATH. Use an absolute path or install the CLI")
    if not prompt.strip() or "\0" in prompt or "\0" in cwd:
        raise ValueError("Use a nonempty prompt and remove any NUL characters")
    if "{model}" in parts:
        _model(model)
    if "{cwd}" in parts and (cwd.startswith("-") or any(c in cwd for c in "\n\r")):
        raise ValueError("Invalid working directory")
    launcher = launch_path(path)
    # Prevent a task that starts with a dash from being parsed as a CLI flag.
    values = {"{prompt}": " " + prompt if prompt.startswith("-") else prompt, "{cwd}": cwd, "{model}": model}
    expanded = [values.get(part, part) for part in parts[1:]]
    # A prompt remains a single non-option argument even if it quotes a flag.
    check_flags([arg for token, arg in zip(parts[1:], expanded) if token != "{prompt}"])
    return launcher + expanded



def launch_path(path):
    if os.name != "nt":
        return [path]
    file = Path(path)
    if file.name.lower() == "npm.cmd":
        script = file.parent / "node_modules/npm/bin/npm-cli.js"
        node = file.with_name("node.exe")
        if node.is_file() and script.is_file():
            return [str(node), str(script)]
    if file.name.lower() == "t3.cmd":
        # The desktop distribution wraps Electron as Node. Don't send a prompt to cmd.exe.
        root = Path(os.environ["LOCALAPPDATA"]) / "Programs/t3code"
        script = root / "resources/server.asar/apps/server/dist/bin.mjs"
        app = root / "T3 Code (Beta).exe"
        if app.is_file() and (root / "resources/server.asar").is_file():
            return [str(app), str(script)]
    return _windows_launcher(file)


def launch_env(cmd):
    if Path(cmd[0]).name == "T3 Code (Beta).exe":
        return {"ELECTRON_RUN_AS_NODE": "1", "T3CODE_DESKTOP_CLI_LAUNCHER": "1",
                "T3CODE_HOME": os.getenv("T3CODE_HOME", str(Path.home() / ".t3"))}
    return {}


BUILTINS, ERRORS = registry.builtins()
CATALOG = {k: (m["name"], m["template"], m["installUrl"]) for k, m in BUILTINS.items()
           if m["kind"] == "cli" and m["status"] != "unsupported" and not m.get("preset")}


def _check(path, args, timeout=20):
    # Arguments here are fixed version/login probes, never prompts or user data.
    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
        cmd = launch_path(path)
        env = cli_environment(tool=Path(path).stem.lower()) | launch_env(cmd)
        proc = subprocess.run(
            [*cmd, *args], timeout=timeout, stdin=subprocess.DEVNULL, env=env,
            stdout=out, stderr=err, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        out.seek(0)
        err.seek(0)
        stdout = out.read(2048).decode("utf-8", "replace").strip()
        stderr = err.read(2048).decode("utf-8", "replace").strip()
    return proc.returncode, stdout or stderr


def entry(m):
    key = m["id"]
    return dict(id=key, name=m["name"], type="cli", template=m["template"], url=m["installUrl"],
                aliases=m["aliases"], kind=m["kind"], path=None, version=None, error=None,
                status="scanning", capabilities=m["capabilities"], install=m["install"],
                verification=m["status"], limitations=m["notes"])


def _identity(m, output):
    tool = m["detect"].lower()
    line = output.splitlines()[0].strip()
    if not re.search(r"\d+\.\d+(?:\.\d+)?", line):
        return False
    names = {tool, m["id"], m["name"].casefold(), *[v.casefold() for v in m["aliases"]]}
    if any(re.search(r"(?<!\w)" + re.escape(word) + r"(?!\w)", line.casefold()) for word in names if word):
        return True
    return None if re.fullmatch(r"v?\d+\.\d+(?:\.\d+)?(?:[-+][\w.-]+)?", line) else False


def executable_stamp(path):
    """Bind a successful check to the executable, npm shim and its entry script."""
    if not path:
        return None
    try:
        result = []
        for file in dict.fromkeys([str(path), *launch_path(path)]):
            info = Path(file).stat()
            result.append([str(file), info.st_dev, info.st_ino, info.st_mtime_ns, info.st_size])
        return result
    except (OSError, ValueError):
        return None


def _probe(m):
    path = locate(m["detect"])
    record = entry(m) | dict(path=path, status="not installed")
    if path:
        try:
            record["status"] = "detected"
            if m["version"]:
                code, output = _check(path, m["version"][1:])
                if code or not output:
                    raise ValueError(f"Version probe failed ({code}). Verify the executable and sign-in.")
                from engine.config import SENSITIVE
                identity = _identity(m, output)
                if SENSITIVE.search(output) or identity is False:
                    raise ValueError("Unexpected product or version. Verify the executable before connecting.")
                if identity is None:
                    if m["id"] in ("codex", "claude"):
                        raise ValueError("Version output did not identify this product. Verify the executable.")
                    record["error"] = "Version only. Confirm the executable path before connecting."
                record["version"] = output.splitlines()[0][:200]
            else:
                record["error"] = "No product probe available. Verify the executable path."
            if m.get("login"):
                try:
                    code, output = _check(path, m["login"][1:])
                except (OSError, subprocess.TimeoutExpired):
                    # An unavailable status service does not make the CLI unavailable.
                    return record
                # Never display, cache or log account details.
                if re.search(r'not logged in|login required|not authenticated|please (?:log|sign) in|"loggedIn":\s*false', output, re.I):
                    record["status"] = "needs login"
        except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
            record.update(status="error", error=str(exc) if isinstance(exc, ValueError)
                          else "Version check failed or timed out. Verify the executable path.")
    return record


def runnable(items):
    return [m for m in items.values() if m["status"] != "unsupported"
            and not m.get("preset") and not m.get("endpoint")]


_probe_lock = threading.Lock()


def paths_only(items):
    # Even one Node or Electron version command can exceed the desktop's
    # entire awake memory budget. Discovery at launch never starts a CLI.
    result = []
    for m in runnable(items):
        path = locate(m["detect"])
        result.append(entry(m) | dict(path=path, status="detected" if path else "not installed"))
    return result


def detect(items=None):
    results = []
    with _probe_lock:
        for m in runnable(BUILTINS if items is None else items):
            row = _probe(m)
            results.append(row)
            if row.get("path"):
                time.sleep(.2)
    return results


def install_command(m):
    args = m["install"]
    if not args or m["id"] not in BUILTINS or args != BUILTINS[m["id"]]["install"]:
        raise ValueError("Use the official installation instructions")
    path = locate(args[0])
    if not path:
        raise ValueError(f"Install {args[0]} first. See {m['installUrl']}")
    return launch_path(path) + args[1:]
