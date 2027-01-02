"""Inspect an exact project root and check out private, per-run branches."""

import os
import re
import subprocess
import tempfile
from pathlib import Path

from engine.agents import cli_environment, executable


class GitError(ValueError):
    """A Git failure must never mean permission to run in place."""


# Per-invocation overrides, never changes the developer's Git configuration.
# https://git-scm.com/docs/git-config#Documentation/git-config.txt-corehooksPath
_OPTIONS = ("-c", "core.hooksPath=/dev/null", "-c", "core.fsmonitor=false",
            "-c", "color.ui=false", "-c", "submodule.recurse=false",
            "-c", "maintenance.auto=false", "-c", "gc.auto=0",
            "-c", "log.showSignature=false", "-c", "commit.gpgSign=false")
_METADATA = {"config", "init", "rev-parse"}


def _terminate(proc):
    """Stop only the process tree we just created, including Git helpers."""
    if os.name == "nt":
        taskkill = Path(os.environ["SystemRoot"]) / "System32" / "taskkill.exe"
        try:
            subprocess.run([str(taskkill), "/PID", str(proc.pid), "/T", "/F"],
                           stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                           env=cli_environment(), creationflags=subprocess.CREATE_NO_WINDOW, timeout=5)
        except (OSError, subprocess.TimeoutExpired):
            pass
    else:
        import signal
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    if proc.poll() is None:
        proc.kill()
    proc.wait()


def _execute(command, path, env, out, err, timeout):
    proc = subprocess.Popen(command, cwd=path, env=env, stdin=subprocess.DEVNULL,
                            stdout=out, stderr=err, start_new_session=os.name != "nt",
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    try:
        return proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        _terminate(proc)
        # Do not put the command, its environment or its arguments in a diagnostic.
        raise subprocess.TimeoutExpired("git", timeout) from None


def _filters(command, path, env, timeout):
    # Ask Git for effective names (including conditional includes) and never
    # load filter commands. An empty process plus empty one-shot commands
    # makes a driver pass data through without executing anything.
    with tempfile.TemporaryFile() as out:
        result = _execute([*command, "config", "--null", "--name-only", "--get-regexp",
                           r"^filter\..*\.(clean|smudge|process|required)$"],
                          path, env, out, subprocess.DEVNULL, timeout)
        if result == 1:
            return []
        out.seek(0)
        data = out.read(65537)
    if result or len(data) > 65536:
        raise GitError("Cannot check this repository's Git filters safely")
    drivers = set()
    for item in data.split(b"\0"):
        if not item:
            continue
        driver = item[7:item.rfind(b".")]
        if not re.fullmatch(rb"[A-Za-z0-9_.-]{1,100}", driver):
            raise GitError("Unsupported Git filter name. Inspect this repository in Git.")
        drivers.add(driver.decode("ascii"))
    overrides = []
    for name in sorted(drivers):
        for option in ("clean=", "smudge=", "process=", "required=false"):
            overrides.extend(("-c", f"filter.{name}.{option}"))
    if sum(map(len, overrides)) > 16000:
        raise GitError("Too many Git filters. Inspect this repository in Git.")
    return overrides


def _push_options(command, path, env, timeout):
    # The empty helper resets the entire list, including URL-specific helpers.
    # Never let the repository replace SSH or launch a prompt program.
    options = ["-c", "credential.helper=", "-c", "core.askPass=", "-c", "core.sshCommand=ssh"]
    # Preserve the standard Git Credential Manager on trusted installations.
    # Only ask Git about the two fixed names or an explicit reset. A worktree
    # cannot authorize a helper or supply a fallback alias for a missing one.
    with tempfile.TemporaryFile() as out:
        code = _execute([*command, "config", "--null", "--show-scope", "--get",
                         "credential.helper", r"^(manager|manager-core|)$"],
                        path, env, out, subprocess.DEVNULL, timeout)
        if not code:
            out.seek(0)
            match = re.fullmatch(rb"(?:system|global)\0(manager|manager-core)\0", out.read(64))
            if match:
                name = match[1].decode("ascii")
                options.extend(("-c", f"alias.credential-{name}=", "-c", f"credential.helper={name}"))
    return options


def git(path: Path, *args: str, limit=65536, timeout=30, exact=False, extra_env=None) -> str:
    program = executable("git.exe" if os.name == "nt" else "git")
    if not program:
        raise GitError("Git was not found on PATH. Install Git and restart the app.")
    env = cli_environment()
    env.update(LC_ALL="C", GIT_TERMINAL_PROMPT="0", GIT_OPTIONAL_LOCKS="0",
               GIT_NO_REPLACE_OBJECTS="1", GIT_NO_LAZY_FETCH="1")
    if extra_env:
        if extra_env.keys() - {"GIT_INDEX_FILE", "GIT_AUTHOR_DATE", "GIT_COMMITTER_DATE"}:
            raise GitError("Unsupported Git environment")
        env.update(extra_env)
    command = [program, *_OPTIONS]
    if args and args[0] not in _METADATA:
        command.extend(_filters(command, path, env, min(timeout, 10)))
    if args and args[0] == "push":
        command.extend(_push_options(command, path, env, min(timeout, 10)))
    # Keep a large repository's complete status listing out of worker memory.
    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
        code = _execute([*command, *args], path, env, out, err, timeout)
        if code:
            err.seek(0)
            detail = err.read(4096).decode("utf-8", "replace").strip()
            raise GitError(detail or f"Git exited with code {code}")
        out.seek(0)
        data = out.read(limit + int(exact))
        if exact:
            if len(data) > limit:
                raise GitError("The full review exceeds the display limit. Review it in Git instead.")
            try:
                return data.decode("utf-8")
            except UnicodeDecodeError:
                raise GitError("This diff contains non-UTF-8 data. Review it in Git instead.") from None
        return data.decode("utf-8", "replace").rstrip("\r\n")


def _has_marker(path: Path) -> bool:
    for parent in (path, *path.parents):
        try:
            (parent / ".git").lstat()
            return True
        except FileNotFoundError:
            continue
    return False


def _check_root(path: Path) -> bool:
    try:
        top = git(path, "rev-parse", "--show-toplevel")
    except GitError as exc:
        # Only Git's specific negative discovery result counts as a non-repo.
        # An unreadable or broken .git file must also fail closed.
        if (str(exc).startswith("fatal: not a git repository")
                and not _has_marker(path)):
            return False
        raise
    if not top or not path.samefile(top):
        raise GitError(f"Select the repository root folder: {top}")
    return True


def info(path: str) -> dict:
    folder = Path(path)
    result = dict(path=path, name=folder.name or path, git=False, branch="", dirty=False,
                  commits=[], error="")
    try:
        if not folder.is_absolute() or not folder.is_dir():
            raise ValueError("Choose an existing local project folder")
        folder = folder.resolve(strict=True)
        result.update(path=str(folder), name=folder.name or str(folder))
        if not _check_root(folder):
            return result
        result["git"] = True
        status = git(folder, "status", "--porcelain=v2", "--branch", "--no-ahead-behind",
                     "--untracked-files=normal").splitlines()
        headers = dict(line[2:].split(" ", 1) for line in status if line.startswith("# "))
        result["dirty"] = any(not line.startswith("# ") for line in status)
        branch, oid = headers.get("branch.head"), headers.get("branch.oid")
        if not branch or not oid:
            raise GitError("Git returned an incomplete status")
        result["branch"] = f"Detached at {oid[:8]}" if branch == "(detached)" else branch
        if oid == "(initial)":
            raise GitError("Create the first commit before starting an isolated run")
        recent = git(folder, "log", "-5", "--no-show-signature", "--format=%h %s", oid, "--")
        result["commits"] = [line[:300] for line in recent.splitlines()[:5]]
    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
        result["error"] = str(exc)
    return result


def baseline(project: Path) -> dict:
    """Resolve a task's starting point once, even if its runs are queued."""
    base, branch = git(project, "rev-parse", "HEAD", "--symbolic-full-name", "HEAD").splitlines()
    if not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", base):
        raise GitError("Could not identify the base commit")
    return dict(base=base, baseBranch=branch)


def isolate(root: Path, run: dict) -> dict:
    """Always create a fresh branch from an immutable commit. Never use -B or -f."""
    for key in ("id", "agent", "taskId"):
        if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,79}", run[key]):
            raise ValueError(f"Invalid run {key}")
    project = Path(run["project"])
    if not project.is_absolute() or not project.is_dir() or not _check_root(project):
        raise GitError("An existing Git project is required for isolation")
    pinned = run if "base" in run else baseline(project)
    base, base_branch = pinned["base"], pinned["baseBranch"]
    if not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", base):
        raise GitError("Could not identify the base commit")
    branch = f"orchestrator/{run['agent']}/{run['taskId']}"
    parent = root.resolve() / "worktrees"
    cwd = parent / run["id"]
    if parent.resolve() != parent or parent.is_relative_to(project.resolve()):
        raise GitError("Choose a data folder outside the repository without a worktrees link")
    parent.mkdir(parents=True, exist_ok=True)
    if os.path.lexists(cwd):
        raise GitError("The worktree directory already exists")
    # Discover worktree-specific filters in the new branch's context before
    # populating its files. A single checkout in the parent would miss these.
    git(project, "worktree", "add", "--no-checkout", "-q", "-b", branch, "--", str(cwd), base, timeout=120)
    git(cwd, "read-tree", "-m", "-u", base, timeout=120)
    return dict(cwd=str(cwd), branch=branch, base=base, baseBranch=base_branch)
