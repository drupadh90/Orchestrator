"""An opt-in text model can propose plain UTF-8 files, never shell commands."""
import json
from pathlib import Path, PureWindowsPath
import re

from engine import projects


def instruction(prompt):
    return (
        'Respond only with a JSON object {"summary":"...", "files":[{"path":"hello.txt",'
        '"content":"complete UTF-8 file contents"}]}. Provide at most 16 text files. '
        'Use simple relative paths, no hidden files. No deletions, commands or markdown fences. '
        'You cannot inspect the repository. Only supply complete files explicitly requested '
        'or provided in the task. If context is insufficient, return an empty files array '
        'and explain what is needed in summary.\n\n' + prompt
    )


def apply(root, run, text):
    """Validate the entire proposal first. All writes stay in this run's private checkout."""
    cwd = Path(run["cwd"])
    if (run.get("inPlace") or run.get("test") or not run["branch"]
            or cwd != root / "worktrees" / run["id"] or cwd.resolve(strict=True) != cwd
            or projects.baseline(cwd) != {"base": run["base"], "baseBranch": "refs/heads/" + run["branch"]}
            or projects.git(cwd, "status", "--porcelain")):
        raise ValueError("Model edits require the unchanged isolated Git worktree")
    try:
        data = json.loads(text)
    except (ValueError, RecursionError):
        raise ValueError("Expected a JSON file proposal") from None
    if (not isinstance(data, dict) or set(data) != {"summary", "files"}
            or not isinstance(data["summary"], str) or not data["summary"].strip()
            or not isinstance(data["files"], list) or len(data["files"]) > 16):
        raise ValueError("Invalid text file proposal")
    writes = {}
    seen = set()
    for entry in data["files"]:
        if (not isinstance(entry, dict) or set(entry) != {"path", "content"}
                or not isinstance(entry["path"], str) or not isinstance(entry["content"], str)
                or "\0" in entry["content"] or len(entry["path"]) > 200):
            raise ValueError("Expected a relative path and text content")
        parts = entry["path"].split("/")
        file = cwd
        for part in parts:
            if (not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9._ -]*", part) or part.endswith((".", " "))
                    or PureWindowsPath(part).is_reserved()):
                raise ValueError("Unsafe or hidden path in file proposal")
            file = file / part
            if file.is_symlink() or file.is_junction() or file.resolve() != file:
                raise ValueError("A file proposal cannot follow links")
        name = entry["path"].casefold()
        if any(name == x or name.startswith(x + "/") or x.startswith(name + "/") for x in seen):
            raise ValueError("Conflicting files in proposal")
        seen.add(name)
        if file.exists():
            if not file.is_file() or file.stat().st_nlink != 1 or file.stat().st_size > 1048576:
                raise ValueError("Expected a regular text file under 1 MiB")
            if "\0" in file.read_text(encoding="utf-8"):
                raise ValueError("Cannot replace binary content")
        writes[file] = entry["content"].encode("utf-8")
    for file, content in writes.items():
        file.parent.mkdir(exist_ok=True, parents=True)
        with file.open("wb" if file.exists() else "xb") as stream:
            stream.write(content)
    return data["summary"].strip()
