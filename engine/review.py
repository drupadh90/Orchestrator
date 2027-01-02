"""Preview complete Git trees and apply only the tree approved by the user."""

import hashlib
import json
import os
import re
import tempfile
import uuid
from pathlib import Path

from engine.projects import GitError, git


MAX_DIFF = 1024 * 1024


class DiffUnavailable(GitError):
    """The file list is valid but the patch is unsafe to display or approve."""
    def __init__(self, reason, files, stat):
        super().__init__(str(reason))
        self.files = files
        self.stat = stat


def _identity(path: Path):
    result = git(path, "rev-parse", "--path-format=absolute", "--show-toplevel", "--git-dir",
                 "--git-common-dir", "HEAD", "--symbolic-full-name", "HEAD", exact=True)
    top, git_dir, common, commit, ref = result.splitlines()
    if Path(top) != path or path.resolve(strict=True) != path:
        raise GitError("The project or worktree path has changed")
    return Path(git_dir), Path(common), commit, ref


def _verify(root: Path, run: dict, moved: Path | None = None):
    project, cwd = Path(run["project"]), Path(run["cwd"])
    owner = (run.get("goal") or {}).get("branchAgent", run["agent"])
    branch = f"orchestrator/{owner}/{run['taskId']}"
    if (run.get("test") or run.get("inPlace") or run.get("status") in ("running", "queued")
            or not re.fullmatch(r"[a-zA-Z0-9_-]+", run["id"])
            or not re.fullmatch(r"[a-f0-9]{40}|[a-f0-9]{64}", run["base"])
            or run["branch"] != branch or cwd != root.resolve() / "worktrees" / run["id"]
            or cwd.is_relative_to(project) or project.is_relative_to(cwd)):
        raise GitError("This run does not have a reviewable, isolated worktree")
    if moved is not None:
        if moved.parent != cwd.parent:
            raise GitError("Unexpected discard location")
        cwd = moved
    _, common, original, target = _identity(project)
    admin, shared, head, ref = _identity(cwd)
    marker = cwd / ".git"
    backlink = admin / "gitdir"
    if (common != shared or admin.parent != common / "worktrees"
            or admin.resolve(strict=True) != admin or ref != "refs/heads/" + branch
            or not marker.is_file() or marker.is_symlink() or backlink.is_symlink()
            or (admin / "locked").exists() or (admin / "index").is_symlink()
            or (admin / backlink.read_text(encoding="utf-8").strip()).resolve() != marker):
        raise GitError("The run's branch or Git worktree registration has changed")
    return project, cwd, original, target, head


def _check_files(path: Path, *, top=True):
    """Check before staging, including Windows directory junctions."""
    with os.scandir(path) as entries:
        for entry in entries:
            if entry.name.lower() == ".git":
                if top:
                    continue
                raise GitError("A nested repository needs manual review in Git")
            if entry.is_symlink() or entry.is_junction():
                raise GitError("This worktree contains links. Review it in Git instead.")
            if entry.is_dir(follow_symlinks=False):
                _check_files(entry.path, top=False)
            elif not entry.is_file(follow_symlinks=False):
                raise GitError("Special files need manual review in Git")


def _tree(cwd: Path, head: str) -> str:
    # Independent index includes untracked, non-ignored files and leaves the
    # developer's real staging area untouched, even if Git fails.
    with tempfile.TemporaryDirectory() as folder:
        env = {"GIT_INDEX_FILE": str(Path(folder) / "index")}
        git(cwd, "read-tree", head, extra_env=env)
        git(cwd, "add", "--all", "--", ".", extra_env=env)
        return git(cwd, "write-tree", extra_env=env)


def _inspect(root: Path, run: dict, moved: Path | None = None):
    project, cwd, original, target, head = _verify(root, run, moved)
    _check_files(cwd)
    base = run["base"]
    tree = _tree(cwd, head)
    compare = ("diff", "--no-renames", "--no-ext-diff", "--no-textconv", "--ignore-submodules=none")
    raw = git(cwd, *compare, "--raw", "-z", base, tree, "--", exact=True)
    files = []
    collision = False
    records = iter(raw.rstrip("\0").split("\0") if raw else [])
    for record in records:
        before, after, _, _, kind = record[1:].split()
        if any(mode not in ("000000", "100644", "100755") for mode in (before, after)):
            raise GitError("Changes to links or submodules require manual review in Git")
        filename = next(records)
        files.append(filename)
        dest = project / filename
        if not dest.resolve().is_relative_to(project) or dest.resolve() != dest:
            raise GitError("The destination traverses a link. Review it in Git instead.")
        if kind == "A" and os.path.lexists(dest):
            collision = True
    try:
        full = git(cwd, *compare, "--stat", "--patch", "--binary", "--full-index", base,
                   tree, "--", limit=MAX_DIFF, exact=True)
    except GitError as exc:
        stat = git(cwd, *compare, "--shortstat", base, tree, "--")
        raise DiffUnavailable(exc, files, stat) from exc
    stat, start, patch = full.partition("\ndiff --git ")
    if files and not start:
        raise GitError("Could not render the complete diff")
    diff = start.lstrip("\n") + patch
    status = git(cwd, "status", "--porcelain=v1", "--no-renames", "-z",
                 "--ignored=matching", "--untracked-files=normal", exact=True)
    # Ignored files and staged versions may have content absent from the final
    # working tree. Never remove the worktree while they exist.
    discard = all(item[:1] in (" ", "?") for item in status.split("\0") if item)
    clean = not git(project, "status", "--porcelain=v1", "--untracked-files=normal")
    merge = (bool(files) and clean and not collision and base == original
             and target == run.get("baseBranch") and target.startswith("refs/heads/"))
    try:
        origin = git(project, "remote", "get-url", "--push", "--all", "origin", exact=True).strip()
    except GitError:
        origin = ""
    push = bool(files and origin and "\n" not in origin and "::" not in origin)
    identity = [run["id"], run["branch"], base, tree, original, target, head, status,
                origin, clean, collision, full]
    token = hashlib.sha256(json.dumps(identity, ensure_ascii=False).encode()).hexdigest()
    view = dict(files=files, stat=stat.strip(), diff=diff, token=token,
                canMerge=merge, canPush=push, canDiscard=discard)
    return view, tree


def snapshot(root: Path, run: dict) -> dict:
    return _inspect(root, run)[0]


def apply(root: Path, run: dict, token: str, action: str) -> str:
    if action not in ("merge", "push", "discard"):
        raise ValueError("Unknown review action")
    view, tree = _inspect(root, run)
    if token != view["token"]:
        raise GitError("The review has changed. Open the latest diff before confirming.")
    if not view["can" + action.title()]:
        raise GitError(f"Cannot {action} this worktree in its current state")
    project = Path(run["project"])
    if action == "discard":
        # Move the exact directory away from its public path before the last
        # inspection. A late write to the old path cannot be removed by Git.
        moved = Path(run["cwd"]).with_name("discard-" + uuid.uuid4().hex)
        git(project, "worktree", "move", "--", run["cwd"], str(moved))
        try:
            current, _ = _inspect(root, run, moved)
            if not current["canDiscard"] or current["token"] != token:
                raise GitError("The worktree changed during discard. Review it again.")
            git(project, "worktree", "remove", "--force", "--", str(moved))
        except Exception:
            try:
                if os.path.lexists(run["cwd"]):
                    raise GitError("The original path is now occupied")
                git(project, "worktree", "move", "--", str(moved), run["cwd"])
            except Exception as restore:
                raise GitError(f"Discard interrupted. Check the worktree at {moved}. {restore}") from restore
            raise
        return "Removed the approved worktree. Committed history remains on the agent branch."

    # Publish only reviewed content. Intermediate agent commits may contain
    # changes the reviewer never saw. The agent's index and branch remain intact.
    date = f"@{int(run.get('finished') or 0)} +0000"
    commit = git(project, "commit-tree", tree, "-p", run["base"], "-m",
                 f"Apply reviewed changes from {run['branch']}",
                 extra_env={"GIT_AUTHOR_DATE": date, "GIT_COMMITTER_DATE": date})
    if action == "merge":
        git(project, "merge", "--ff-only", "--no-autostash", "--no-overwrite-ignore", commit)
        return f"Merged reviewed changes in commit {commit[:12]}."
    try:
        git(project, "push", "--no-follow-tags", "--recurse-submodules=no", "origin",
            f"{commit}:refs/heads/{run['branch']}", timeout=120)
    except GitError:
        # Git errors can contain a private URL, including embedded credentials.
        raise GitError("Git push failed. Check origin, authentication and branch history in Git.") from None
    return f"Pushed reviewed changes to origin/{run['branch']}."
