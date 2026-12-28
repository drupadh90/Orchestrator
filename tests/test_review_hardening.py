from pathlib import Path

import pytest

from engine import review
from engine.projects import GitError
from test_chat import chat, git, repo
from test_reports import complete
from test_review import checkout


def test_queue_keeps_submitted_commit_and_branch(chat, repo):
    svc, _ = chat
    path = svc.project_add(str(repo))["path"]
    request = dict(project=path, prompt="@all compare")
    plan = svc.chat(request)
    assert plan["kind"] == "plan" and not svc.list_runs()
    one, two = svc.chat(dict(request, planToken=plan["token"]))["runs"]
    git(repo, "switch", "-c", "later")
    (repo / "base").write_text("updated")
    git(repo, "commit", "-am", "later")
    complete(svc, one, "first")
    queued = svc.run(two["id"])
    assert queued["base"] == one["base"]
    assert queued["baseBranch"] == one["baseBranch"] == "refs/heads/main"
    assert (Path(queued["cwd"]) / "base").read_text() == "original"


def test_archived_diff_when_worktree_is_gone(chat, repo):
    svc, _ = chat
    path = svc.project_add(str(repo))["path"]
    run, = svc.chat(dict(project=path, prompt="@one change"))["runs"]
    complete(svc, run, "saved version")
    key = run["id"]
    live = svc.diff(key)
    git(repo, "worktree", "remove", "--force", run["cwd"])
    saved = svc.diff(key)
    assert "read-only" in saved["diff"] and "+saved version" in saved["diff"]
    assert not saved["token"] and not any(v for k, v in saved.items() if k.startswith("can"))
    with pytest.raises(ValueError):
        svc.action(dict(id=key, token=live["token"], action="merge", confirmed=True))


def test_discard_archives_approved_edits(chat, repo):
    svc, _ = chat
    path = svc.project_add(str(repo))["path"]
    run, = svc.chat(dict(project=path, prompt="@one change"))["runs"]
    complete(svc, run, "saved")
    (Path(run["cwd"]) / "after.txt").write_text("later edits")
    key = run["id"]
    view = svc.diff(key)
    svc.action(dict(id=key, token=view["token"], action="discard", confirmed=True))
    assert "after.txt" in svc.get_report(key)["files"]
    assert svc.diff(key)["diff"] == view["diff"]


def test_change_during_discard_restores_worktree(tmp_path, checkout, monkeypatch):
    _, run, cwd = checkout
    view = review.snapshot(tmp_path, run)
    original = review.git

    def racing_write(path, *args, **kwargs):
        if args[:2] == ("worktree", "move") and args[-2] == str(cwd):
            (cwd / "app").write_text("last-minute update")
        return original(path, *args, **kwargs)

    monkeypatch.setattr(review, "git", racing_write)
    with pytest.raises(GitError, match="changed during discard"):
        review.apply(tmp_path, run, view["token"], "discard")
    assert (cwd / "app").read_text() == "last-minute update"


def test_oversized_diff_still_reports_files(chat, repo, monkeypatch):
    svc, _ = chat
    path = svc.project_add(str(repo))["path"]
    run, = svc.chat(dict(project=path, prompt="@one change"))["runs"]
    monkeypatch.setattr(review, "MAX_DIFF", 32)
    complete(svc, run, "some text")
    report = svc.get_report(run["id"])
    assert report["files"] == ["new.txt"]
    assert "display limit" in report["stat"]
    with pytest.raises(GitError):
        svc.diff(run["id"])
