from pathlib import Path

import pytest

from engine import projects
from engine.projects import git, info, isolate


def test_mount_point_discovery_preserves_broken_marker_guard(tmp_path, monkeypatch):
    def missing(*args):
        raise projects.GitError("fatal: not a git repository (or any parent up to mount point /)")

    monkeypatch.setattr(projects, "git", missing)
    assert not projects._check_root(tmp_path)
    (tmp_path / ".git").write_text("broken")
    with pytest.raises(projects.GitError, match="mount point"):
        projects._check_root(tmp_path)


@pytest.fixture
def repo(tmp_path):
    project = tmp_path / "test project"
    project.mkdir()
    git(project, "init", "-q", "-b", "main")
    (project / "tracked.txt").write_text("original")
    git(project, "add", "tracked.txt")
    git(project, "-c", "user.name=Test", "-c", "user.email=test@example.com",
        "commit", "-qm", "Initial state", "--no-gpg-sign")
    return project


def run(repo, key="r1", agent="codex"):
    return dict(id=key, agent=agent, taskId="t1", project=str(repo))


def test_project_and_parallel_worktrees(repo, tmp_path):
    data = tmp_path / "app data"
    result = info(str(repo))
    assert result["git"] and not result["dirty"] and result["branch"] == "main"
    assert result["commits"][0].endswith("Initial state")
    (repo / "tracked.txt").write_text("unsaved")
    assert info(str(repo))["dirty"]
    first = isolate(data, run(repo))
    second = isolate(data, run(repo, "r2", "claude"))
    assert first["base"] == second["base"] == git(repo, "rev-parse", "HEAD")
    assert first["branch"] == "orchestrator/codex/t1"
    assert info(first["cwd"])["branch"] == first["branch"]
    assert info(second["cwd"])["branch"] == "orchestrator/claude/t1"
    (Path(first["cwd"]) / "tracked.txt").write_text("changed")
    assert (Path(second["cwd"]) / "tracked.txt").read_text() == "original"
    assert (repo / "tracked.txt").read_text() == "unsaved"
    with pytest.raises(projects.GitError, match="already exists"):
        isolate(data, run(repo))
    with pytest.raises(projects.GitError):
        isolate(data, run(repo, "r3"))  # Same branch cannot be reset.


def test_missing_broken_unborn_and_non_git_are_distinct(tmp_path):
    folder = tmp_path / "plain"
    assert info(str(folder))["error"]
    folder.mkdir()
    plain = info(str(folder))
    assert not plain["git"] and not plain["error"]
    with pytest.raises(projects.GitError):
        isolate(tmp_path, run(folder))
    git(folder, "init", "-q")
    unborn = info(str(folder))
    assert unborn["git"] and "first commit" in unborn["error"]
    damaged = tmp_path / "damaged"
    (damaged / ".git").mkdir(parents=True)
    assert info(str(damaged))["error"]


def test_disallow_nested_and_traversal(repo, tmp_path):
    sub = repo / "sub"
    sub.mkdir()
    assert "repository root" in info(str(sub))["error"]
    with pytest.raises(projects.GitError):
        isolate(tmp_path, run(sub))
    with pytest.raises(ValueError):
        isolate(tmp_path, run(repo, "../escape"))
    with pytest.raises(ValueError):
        isolate(repo / "data", run(repo))


def test_git_failures_do_not_authorize_in_place(monkeypatch, repo, tmp_path):
    monkeypatch.setenv("GIT_DIR", str(tmp_path / "elsewhere"))
    assert info(str(repo))["git"]
    monkeypatch.setenv("PATH", str(tmp_path))
    assert "PATH" in info(str(repo))["error"]
    with pytest.raises(projects.GitError):
        isolate(tmp_path, run(repo))
