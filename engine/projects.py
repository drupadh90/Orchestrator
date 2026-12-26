"""Inspect an exact project root and check out private, per-run branches."""

import os
import re
import subprocess
import tempfile
from pathlib import Path

from engine.agents import executable


class GitError(ValueError):
    """A Git failure must never mean permission to run in place."""


def git(path: Path, *args: str, limit=65536, timeout=30, exact=False, extra_env=None) -> str:
    program = executable("git")
    if not program:
        raise GitError("Git was not found on PATH. Install Git and restart the app.")
    env = os.environ.copy()
    for key in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR",
                "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES",
                "GIT_CEILING_DIRECTORIES", "GIT_CONFIG_COUNT", "GIT_CONFIG_PARAMETERS"):
        env.pop(key, None)
    env.update(LC_ALL="C", GIT_TERMINAL_PROMPT="0", GIT_OPTIONAL_LOCKS="0",
               GIT_NO_REPLACE_OBJECTS="1")
    if extra_env:
        env.update(extra_env)
    # Keep a large repository's complete status listing out of worker memory.
    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
        proc = subprocess.run(
            [program, "-c", "color.ui=false", "-c", "core.fsmonitor=false", *args],
            cwd=path, env=env, stdin=subprocess.DEVNULL, stdout=out, stderr=err,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), timeout=timeout,
        )
        if proc.returncode:
            err.seek(0)
            detail = err.read(4096).decode("utf-8", "replace").strip()
            raise GitError(detail or f"Git exited with code {proc.returncode}")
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
        if (str(exc).startswith("fatal: not a git repository (or any of the parent directories)")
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
    git(project, "worktree", "add", "-q", "-b", branch, "--", str(cwd), base, timeout=120)
    return dict(cwd=str(cwd), branch=branch, base=base, baseBranch=base_branch)
