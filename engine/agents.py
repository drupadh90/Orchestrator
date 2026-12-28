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


def validate(template: str, protocol=False) -> list[str]:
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
    executable_name = Path(parts[0].rstrip(" .")).stem.lower()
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


def argv(template: str, prompt: str, cwd: str, model="", protocol=False) -> list[str]:
    """Return direct process arguments, keeping even multiline prompts atomic."""
    parts = validate(template, protocol)
    path = locate(parts[0])
    if not path:
        raise ValueError(f"Cannot find {parts[0]} on PATH. Use an absolute path or install the CLI")
    if not prompt.strip() or "\0" in prompt or "\0" in cwd:
        raise ValueError("Use a nonempty prompt and remove any NUL characters")
    if "{model}" in parts and (not model or model.startswith("-")):
        raise ValueError("Configure a valid model in the adapter")
    launcher = launch_path(path)
    # Prevent a task that starts with a dash from being parsed as a CLI flag.
    values = {"{prompt}": " " + prompt if prompt.startswith("-") else prompt, "{cwd}": cwd, "{model}": model}
    return launcher + [values.get(part, part) for part in parts[1:]]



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


def _check(path, args):
    # Arguments here are fixed version/login probes, never prompts or user data.
    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
        proc = subprocess.run(
            # Some Node-based clients load the entire CLI just to show a
            # version. These bounded probes run outside workspace startup.
            [path, *args], timeout=20, stdin=subprocess.DEVNULL,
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
                status="scanning", capabilities=m["capabilities"], install=m["install"])


def _probe(m):
    path = locate(m["detect"])
    record = entry(m) | dict(path=path, status="not installed")
    if path:
        try:
            record["status"] = "detected"
            if m["version"]:
                code, output = _check(path, m["version"][1:])
                if code or not output:
                    raise ValueError(output[:200] or f"Version probe returned {code} with no output")
                record["version"] = output.splitlines()[0][:200]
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
            record.update(status="error", error=str(exc))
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
