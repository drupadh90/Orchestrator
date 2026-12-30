"""Exercise Git itself, including the checkout in a newly added worktree."""
from pathlib import Path
import subprocess
import sys
import tempfile
import time

import pytest

from engine import projects, review
from engine.projects import git
from test_projects import repo


def test_no_repository_code_runs_during_inspection_checkout_or_review(repo, tmp_path):
    sentinel = tmp_path / "unexpected"
    # Disposable test repositories only. Every hook/filter would leave a marker.
    command = f"echo unexpected >> '{sentinel.as_posix()}'"
    hooks = tmp_path / "hooks"
    hooks.mkdir()
    for name in ("post-checkout", "post-index-change", "reference-transaction"):
        hook = hooks / name
        hook.write_text(f"#!/bin/sh\n{command}\n", newline="\n")
        hook.chmod(0o755)
    git(repo, "config", "core.hooksPath", hooks.as_posix())
    git(repo, "config", "core.fsmonitor", command)
    git(repo, "config", "filter.Test.clean", command + "; cat")
    git(repo, "config", "filter.Test.smudge", command + "; cat")
    git(repo, "config", "filter.Test.required", "true")
    (repo / ".gitattributes").write_text("tracked.txt filter=Test\n")
    git(repo, "add", ".")
    git(repo, "-c", "user.name=Test", "-c", "user.email=test@example.com", "commit", "-qm", "attributes")
    (repo / "tracked.txt").write_text("changed")
    assert projects.info(str(repo))["dirty"]
    assert not sentinel.exists()
    run = dict(id="demo", agent="demo", taskId="test", project=str(repo), status="succeeded")
    run.update(projects.isolate(tmp_path, run))
    cwd = Path(run["cwd"])
    assert (cwd / "tracked.txt").read_text() == "original"
    git(repo, "config", "filter.Test.process", command)
    (cwd / "tracked.txt").write_text("review this")
    assert review.snapshot(tmp_path, run)["files"] == ["tracked.txt"]
    assert not sentinel.exists()


def test_invalid_driver_name_fails_closed(repo):
    git(repo, "config", "filter.not allowed.clean", "cat")
    assert "filter" in projects.info(str(repo))["error"]
    with pytest.raises(projects.GitError, match="filter"):
        git(repo, "add", ".")


def test_child_process_cannot_outlive_timeout(tmp_path):
    marker = tmp_path / "escaped"
    child = "from pathlib import Path; import time; time.sleep(2); Path('escaped').touch()"
    script = (
        "import subprocess, sys, time; from pathlib import Path; "
        f"subprocess.Popen([sys.executable, '-I', '-S', '-c', {child!r}]); "
        "Path('started').touch(); time.sleep(10)"
    )
    with tempfile.TemporaryFile() as sink, pytest.raises(subprocess.TimeoutExpired):
        projects._execute([sys.executable, "-I", "-S", "-c", script], tmp_path,
                          projects.cli_environment(), sink, sink, 1.5)
    assert (tmp_path / "started").exists()
    time.sleep(2)
    assert not marker.exists()


def test_no_process_injection_environment(repo, monkeypatch):
    import os
    # Appending avoids deleting a pre-existing empty value on Windows.
    index = int(os.environ.get("GIT_CONFIG_COUNT", "0"))
    monkeypatch.setenv("GIT_CONFIG_COUNT", str(index + 1))
    monkeypatch.setenv(f"GIT_CONFIG_KEY_{index}", "orchestrator.inject")
    monkeypatch.setenv(f"GIT_CONFIG_VALUE_{index}", "private")
    with pytest.raises(projects.GitError):
        git(repo, "config", "--get", "orchestrator.inject")
    with pytest.raises(projects.GitError, match="environment"):
        git(repo, "status", extra_env={"ORCHESTRATOR_MCP_TOKEN": "private"})
