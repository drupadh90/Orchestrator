"""Pinned, per-workspace tools. No shell, installer script, PATH mutation or credential import."""

from __future__ import annotations

import hashlib
import os
import platform
import shutil
import stat
import subprocess
import tempfile
import time
import uuid
import zipfile
from functools import lru_cache
from pathlib import Path
from urllib.request import urlopen

from engine import agents

VERSION = "0.178.0"
EXE = "codex-x86_64-pc-windows-msvc.exe"
URL = f"https://github.com/openai/codex/releases/download/rust-v{VERSION}/{EXE}.zip"
SIZE = 204292953
SHA256 = "643ded08193b3212796d5674532ddc4d0b0ea070c7a1148f694ab60acb3ff675"
# SHA256 of sorted, newline-joined "relative/path:SHA256" after renaming EXE to codex.exe.
TREE = "331ffffee6b0b347b4f1507f6da9faeaa39573aee495cd5b53ffda7eb7177d73"
ACTIONS = {"install", "update", "repair", "uninstall", "login", "verify"}
MARKER = ".orchestrator-codex"
HELLO = b"Hello Orchestrator"
TASK = ("Create only hello.txt in this directory. Write exactly the 18 ASCII bytes "
        "Hello Orchestrator, no quotes, BOM, trailing newline or spaces. Reply OK.")


def path_for(root):
    return root / "tools" / "codex" / "codex.exe"


def _real(path):
    if path.is_symlink() or getattr(path, "is_junction", lambda: False)():
        raise ValueError("Managed tool folders cannot contain links or junctions")
    if path.exists() and getattr(path.stat(), "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise ValueError("Managed tool folders cannot use reparse points")


def _owned(folder):
    for part in (folder.parent, folder, folder / MARKER):
        _real(part)
    marker = folder / MARKER
    if folder.exists() and (not marker.is_file() or marker.stat().st_size != 64 or
                            marker.read_bytes() != SHA256.encode()):
        raise ValueError("Unknown tools/codex folder. Move it aside before installing.")


def _signature(folder):
    _owned(folder)
    files = []
    for base, dirs, names in os.walk(folder, followlinks=False):
        for name in dirs + names:
            path = Path(base, name)
            _real(path)
            if name in names and path != folder / MARKER:
                info = path.stat()
                files.append((path.relative_to(folder).as_posix(), info.st_size,
                              info.st_mtime_ns, info.st_ctime_ns, info.st_ino))
        if len(files) > 1000:
            raise ValueError("Unexpected files in managed tool folder")
    return tuple(sorted(files))


@lru_cache(maxsize=4)
def _tree(folder, signature):
    values = []
    for name, *_ in signature:
        with (folder / name).open("rb") as stream:
            values.append(name + ":" + hashlib.file_digest(stream, "sha256").hexdigest())
    return hashlib.sha256("\n".join(values).encode()).hexdigest()


def check_managed(path, tool):
    if tool != "codex" or path.name != "codex.exe" or _tree(path.parent, _signature(path.parent)) != TREE:
        raise ValueError("Managed package is missing or changed. Repair Codex in Connect.")
    return str(path)


def plan(root, action):
    if action not in ACTIONS:
        raise ValueError("Unknown managed tool action")
    if os.name != "nt" or platform.machine().lower() not in ("amd64", "x86_64"):
        raise ValueError("Managed Codex requires Windows x64. See the official install guide.")
    path = path_for(root)
    _owned(path.parent)
    if path.parent.exists() == (action == "install"):
        raise ValueError("Installation state changed. Refresh Connect and try again.")
    return dict(action=action, publisher="OpenAI", version=VERSION, url=URL, sha256=SHA256,
                bytes=SIZE, executable=str(path))


def _download(archive, deadline):
    digest = hashlib.sha256()
    total = 0
    with urlopen(URL, timeout=60) as response, archive.open("xb") as target:
        if not response.geturl().startswith("https://"):
            raise ValueError("Insecure installer redirect")
        while chunk := response.read(1024 * 1024):
            total += len(chunk)
            if total > SIZE or time.monotonic() > deadline:
                raise ValueError("Codex download exceeded its expected size or deadline. Retry Install.")
            digest.update(chunk)
            target.write(chunk)
    if total != SIZE or digest.hexdigest() != SHA256:
        raise ValueError("Codex download failed SHA-256 verification. Nothing was installed.")


def _stage(archive, folder):
    with zipfile.ZipFile(archive) as bundle:
        for item in bundle.infolist():
            name = item.filename
            if (name.startswith("/") or ":" in name or "\\" in name or ".." in name.split("/")
                    or stat.S_ISLNK(item.external_attr >> 16)):
                raise ValueError("Unsafe path in CLI package")
        bundle.extractall(folder)
    (folder / EXE).rename(folder / "codex.exe")
    (folder / MARKER).write_text(SHA256, encoding="ascii")
    path = check_managed(folder / "codex.exe", "codex")
    code, text = agents._check(path, ["--version"])
    if code or text.strip() != "codex-cli " + VERSION:
        raise ValueError("Codex product or version check failed. Previous installation retained.")


def _replace(path, action, deadline):
    folder, tools = path.parent, path.parent.parent
    _owned(folder)
    tools.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=tools, prefix=".stage-") as scratch:
        stage = Path(scratch) / "new"
        if action != "uninstall":
            archive = Path(scratch) / "package.zip"
            _download(archive, deadline)
            _stage(archive, stage)
        _owned(folder)
        old = None
        preserved = False
        if folder.exists():
            # Never remove unknown user files. Quarantine modified installs beside the package.
            preserved = _tree(folder, _signature(folder)) != TREE
            old = tools / ("codex-backup-" + uuid.uuid4().hex) if preserved else Path(scratch) / "old"
            folder.rename(old)
        if action != "uninstall":
            try:
                stage.rename(folder)
            except BaseException:
                if old:
                    old.rename(folder)
                raise
        return f" Modified files preserved at {old}." if preserved else ""


def _run(command, cwd, timeout):
    # Suppress login/account details and provider output, including on failure.
    with subprocess.Popen(command, cwd=cwd, env=agents.cli_environment(tool="codex"),
                          stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)) as proc:
        close = proc.kill
        try:
            if os.name == "nt":
                from engine.protocols import _windows_job
                close = _windows_job(proc)
            return proc.wait(timeout=timeout)
        finally:
            close()


def signed_in(path):
    try:
        code, status = agents._check(str(path), ["login", "status"], timeout=45)
    except subprocess.TimeoutExpired:
        raise ValueError("The managed Codex login check timed out. Retry Verify after the device is less busy.") from None
    return not code and status.casefold().startswith("logged in using chatgpt")


def verify(path, timeout):
    from engine.projects import git, GitError
    with tempfile.TemporaryDirectory(prefix="orchestrator-verify-") as scratch:
        repo = Path(scratch)
        try:
            git(repo, "init", "--quiet", "--template=")
        except GitError:
            raise ValueError("Install Git for Windows to run the isolated file check.") from None
        command = agents.argv(agents.BUILTINS["codex"]["template"], TASK, scratch,
                              managed_path=str(path))
        code = _run(command, repo, timeout)
        file = repo / "hello.txt"
        _real(file)
        if (code or set(repo.iterdir()) != {file, repo / ".git"} or not file.is_file()
                or file.stat().st_size != len(HELLO) or file.read_bytes() != HELLO):
            raise ValueError(f"Codex edit check failed (exit {code}). Expected only hello.txt with "
                             "18 exact bytes. Check login, sandbox and quota, then retry Verify.")
        return "Verified hello.txt with exactly 18 bytes in a disposable repository."


def perform(root, action):
    plan(root, action)
    path = path_for(root)
    deadline = time.monotonic() + 240
    note = ""
    if action in ("install", "update", "repair", "uninstall"):
        note = _replace(path, action, deadline - 30)
        if action == "uninstall":
            return dict(message="Uninstalled managed Codex. Account settings were preserved." + note)
    check_managed(path, "codex")
    if action in ("update", "repair"):
        message = (f"Reinstalled pinned Codex {VERSION}." if action == "update"
                   else f"Codex {VERSION} installed.")
        return dict(message=message + " Verify to enable editing." + note)
    if not signed_in(path):
        # Never run a metered API request or replace existing API authentication.
        code, status = agents._check(str(path), ["login", "status"])
        if not code:
            return dict(message="Switch Codex to ChatGPT login before testing. Existing credentials were preserved." + note)
        if action == "verify" or "not logged in" not in status.casefold():
            return dict(message="Sign in with ChatGPT to run the edit test." + note)
        if _run([str(path), "login"], path.parent, max(1, min(120, deadline - time.monotonic()))) or not signed_in(path):
            return dict(message="Codex installed. Sign-in did not finish. Retry Login from Connect." + note)
    message = verify(path, max(1, min(120, deadline - time.monotonic())))
    return dict(message=message + note, verified=True)
