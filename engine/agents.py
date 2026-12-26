"""Discover CLI executables without running a shell or inferring credentials."""

import os
import re
import shlex
import shutil
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

# Each template is split into argv *before* substituting the prompt.
# See docs/agents.md for the corresponding command reference.
CATALOG = {
    "codex": ("Codex", "codex exec --sandbox workspace-write {prompt}",
              "https://developers.openai.com/codex/cli/"),
    "claude": ("Claude Code", "claude -p {prompt}",
               "https://code.claude.com/docs/en/quickstart"),
    "gemini": ("Gemini CLI", "gemini -p {prompt}",
               "https://geminicli.com/docs/get-started/installation/"),
    "opencode": ("OpenCode", "opencode run {prompt}", "https://opencode.ai/docs/"),
    "aider": ("Aider", "aider --no-auto-commits --message {prompt}",
              "https://aider.chat/docs/install.html"),
    "agy": ("Antigravity", "agy --print {prompt}",
            "https://antigravity.google/docs/getting-started/?tab=cli"),
    "grok": ("Grok Build", "grok -p {prompt}", "https://docs.grok.com/build/overview"),
}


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


def validate(template: str) -> list[str]:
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
    if parts.count("{prompt}") != 1:
        raise ValueError("Use {prompt} exactly once as a separate argument")
    for arg in parts[1:]:
        if placeholder.search(arg) and arg not in ("{prompt}", "{cwd}"):
            raise ValueError("Only separate {prompt} and {cwd} placeholders are supported")
        if arg in ("|", "&&", ";", "||", "&", "<", ">", ">>"):
            raise ValueError("Shell operators are unsupported. Use the executable directly")
        if arg.lower().startswith(("--dangerously-", "--yolo", "--skip-permissions")) or (
            arg.rsplit("=", 1)[-1].lower() in ("danger-full-access", "bypasspermissions", "yolo")
        ):
            raise ValueError("Remove flags that bypass sandbox or permission checks")
    executable_name = Path(parts[0].rstrip(" .")).stem.lower()
    if executable_name in {
        "cmd", "command", "powershell", "pwsh", "wsl", "sh", "bash", "zsh", "dash", "fish",
    }:
        raise ValueError("Use a direct executable instead of a command shell")
    for prev, arg in zip(parts, parts[1:]):
        if prev in ("-c", "-e", "--eval", "--command") and arg in ("{prompt}", "{cwd}"):
            raise ValueError("Placeholders cannot supply code to an interpreter")
    return parts


def resolve(template: str) -> str | None:
    """Resolve a command for display without invoking or expanding it."""
    return executable(validate(template)[0])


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


def argv(template: str, prompt: str, cwd: str) -> list[str]:
    """Return direct process arguments, keeping even multiline prompts atomic."""
    parts = validate(template)
    path = executable(parts[0])
    if not path:
        raise ValueError(f"Cannot find {parts[0]} on PATH. Use an absolute path or install the CLI")
    if not prompt.strip() or "\0" in prompt or "\0" in cwd:
        raise ValueError("Use a nonempty prompt and remove any NUL characters")
    launcher = _windows_launcher(Path(path)) if os.name == "nt" else [path]
    # Prevent a task that starts with a dash from being parsed as a CLI flag.
    values = {"{prompt}": " " + prompt if prompt.startswith("-") else prompt, "{cwd}": cwd}
    return launcher + [values.get(part, part) for part in parts[1:]]


def _version(path: str) -> str:
    # Files keep memory bounded even if --version is unusually noisy. Unlike
    # PIPE they won't hold up shutdown when a wrapper leaves a child running.
    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
        proc = subprocess.run(
            [path, "--version"], timeout=6, stdin=subprocess.DEVNULL,
            stdout=out, stderr=err, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        out.seek(0)
        err.seek(0)
        stdout = out.read(1024).decode("utf-8", "replace").strip()
        stderr = err.read(1024).decode("utf-8", "replace").strip()
    if proc.returncode:
        raise ValueError(stderr or stdout or f"--version exited with code {proc.returncode}")
    if not (stdout or stderr):
        raise ValueError("--version produced no output")
    return (stdout or stderr).splitlines()[0][:200]


def _probe(agent_id: str) -> dict:
    name, template, url = CATALOG[agent_id]
    path = executable(agent_id)
    record = dict(id=agent_id, name=name, type="cli", template=template, url=url,
                  path=path, version=None, error=None, status="not installed")
    if path:
        try:
            record.update(version=_version(path), status="detected")
        except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
            record.update(status="error", error=str(exc))
    return record


def detect() -> list[dict]:
    """Probe independent tools concurrently and preserve catalog order."""
    with ThreadPoolExecutor(max_workers=3) as pool:
        return list(pool.map(_probe, CATALOG))
