import time
from pathlib import Path

import pytest

from engine import review
from engine.projects import GitError, git, isolate


@pytest.fixture
def checkout(tmp_path):
    project = tmp_path / "source files"
    project.mkdir()
    git(project, "init", "-q", "-b", "main")
    git(project, "config", "--local", "user.name", "Test")
    git(project, "config", "--local", "user.email", "test@example.com")
    git(project, "config", "--local", "commit.gpgSign", "false")
    (project / "app").write_text("original\n")
    (project / ".gitignore").write_text("*.private\n")
    git(project, "add", ".")
    git(project, "commit", "-qm", "before")
    run = dict(id="run1", taskId="task1", agent="fake", project=str(project),
               status="succeeded", finished=time.time())
    run.update(isolate(tmp_path, run))
    cwd = Path(run["cwd"])
    (cwd / "app").write_text("new\n")
    (cwd / "new file.txt").write_text("added\n")
    return project, run, cwd


def test_merge_only_reviewed_tree_including_new_files(tmp_path, checkout):
    project, run, cwd = checkout
    view = review.snapshot(tmp_path, run)
    assert view["files"] == ["app", "new file.txt"]
    assert "+added" in view["diff"] and "2 files changed" in view["stat"]
    assert view["canMerge"] and view["canDiscard"] and not view["canPush"]
    assert git(cwd, "diff", "--cached") == ""
    (cwd / "new file.txt").write_text("revised\n")
    with pytest.raises(GitError, match="changed"):
        review.apply(tmp_path, run, view["token"], "merge")
    assert (project / "app").read_text() == "original\n"
    view = review.snapshot(tmp_path, run)
    review.apply(tmp_path, run, view["token"], "merge")
    assert (project / "app").read_text() == "new\n"
    assert (project / "new file.txt").read_text() == "revised\n"
    assert git(project, "status", "--porcelain") == ""
    assert not review.snapshot(tmp_path, run)["canMerge"]


def test_protect_original_branch_and_worktree(tmp_path, checkout):
    project, run, cwd = checkout
    git(project, "switch", "-qc", "another")
    assert not review.snapshot(tmp_path, run)["canMerge"]
    git(project, "switch", "-q", "main")
    (project / "app").write_text("my edit")
    assert not review.snapshot(tmp_path, run)["canMerge"]
    git(cwd, "switch", "-qc", "replaced")
    with pytest.raises(GitError):
        review.snapshot(tmp_path, run)
    with pytest.raises(GitError):
        review.snapshot(tmp_path, run | {"cwd": str(project)})


def test_protect_ignored_files_and_discard_only_explicit_run(tmp_path, checkout):
    project, run, cwd = checkout
    view = review.snapshot(tmp_path, run)
    (cwd / "key.private").write_text("ignored")
    assert not review.snapshot(tmp_path, run)["canDiscard"]
    with pytest.raises(GitError):
        review.apply(tmp_path, run, view["token"], "discard")
    assert (cwd / "key.private").read_text() == "ignored"
    (cwd / "key.private").rename(tmp_path / "key.private")
    (project / "keep.private").write_text("important")
    (cwd / ".gitignore").write_text("")
    (cwd / "keep.private").write_text("collision")
    view = review.snapshot(tmp_path, run)
    assert not view["canMerge"]
    review.apply(tmp_path, run, view["token"], "discard")
    assert not cwd.exists()
    assert (project / "keep.private").read_text() == "important"
    assert git(project, "rev-parse", "HEAD") == run["base"]


def test_partial_and_staged_changes(tmp_path, checkout, monkeypatch):
    _, run, cwd = checkout
    git(cwd, "add", "app")
    (cwd / "app").write_text("different\n")
    assert not review.snapshot(tmp_path, run)["canDiscard"]
    assert "+new" in git(cwd, "diff", "--cached")
    monkeypatch.setattr(review, "MAX_DIFF", 20)
    with pytest.raises(GitError, match="display limit"):
        review.snapshot(tmp_path, run)


def test_push_only_to_disposable_local_bare_repository(tmp_path, checkout):
    project, run, _ = checkout
    remote = tmp_path / "local.git"
    git(tmp_path, "init", "--bare", "-q", str(remote))
    git(project, "remote", "add", "origin", str(remote))
    view = review.snapshot(tmp_path, run)
    assert view["canPush"]
    review.apply(tmp_path, run, view["token"], "push")
    assert git(remote, "show", run["branch"] + ":new file.txt") == "added"
    assert git(project, "rev-parse", "HEAD") == run["base"]
