import subprocess
import sys
from pathlib import Path

import pytest

from engine.service import Service


def git(path, *args):
    return subprocess.check_output(["git", "-C", str(path), *args], text=True).strip()


@pytest.fixture
def chat(tmp_path, monkeypatch):
    events = []
    svc = Service(tmp_path / "state", lambda m, p: events.append((m, p)))
    monkeypatch.setattr("engine.agents.detect", lambda: [])
    for name in ["one", "two"]:
        svc.save_agent(dict(name=name, template=f'"{sys.executable}" "{tmp_path / "fake.py"}" {{prompt}}'))
    svc.put("connected", {"one": True, "two": True})
    return svc, events


@pytest.fixture
def repo(tmp_path):
    path = tmp_path / "original"
    path.mkdir()
    git(path, "init", "-b", "main")
    git(path, "config", "user.name", "Local Test")
    git(path, "config", "user.email", "test@example.invalid")
    (path / "base").write_text("original")
    git(path, "add", ".")
    git(path, "commit", "-m", "initial")
    return path


def test_queue_worktrees_and_refs(repo, chat):
    svc, events = chat
    path = svc.project_add(str(repo))["path"]
    args = {"project": path, "refs": [str(repo / "base")]}
    assert svc.chat(dict(args, prompt="Write a test"))["kind"] == "pick"
    runs = svc.chat(dict(args, prompt="@all Write a test"))["runs"]
    assert [r["status"] for r in runs] == ["running", "queued"]
    spec = next(p for m, p in events if m == "pty.start")
    assert str(repo / "base") in spec["argv"][-1]
    (Path(spec["cwd"]) / "base").write_text("separate")
    svc.call("pty.exit", {"id": runs[0]["id"], "code": 0})
    second = svc.run(runs[1]["id"])
    assert second["status"] == "running"
    assert second["cwd"] != spec["cwd"]
    assert (Path(second["cwd"]) / "base").read_text() == "original"
    assert (repo / "base").read_text() == "original"
    assert len(svc.messages()) == 2


def test_in_place_requires_explicit_consent(chat, tmp_path):
    svc, events = chat
    folder = tmp_path / "plain"
    folder.mkdir()
    path = svc.project_add(str(folder))["path"]
    args = dict(project=path, prompt="@one review")
    assert svc.chat(args)["kind"] == "confirm"
    assert not any(m == "pty.start" for m, _ in events)
    assert svc.chat(dict(args, confirmInPlace=True))["runs"][0]["cwd"] == path


def test_per_agent_and_global_limits(chat, repo):
    svc, _ = chat
    path = svc.project_add(str(repo))["path"]
    svc.save({"concurrency": 2})
    first, second, third = [svc.chat(dict(project=path, prompt=p))["runs"][0]
                             for p in ("ask one to run", "@one again", "@two also")]
    assert [first["status"], second["status"], third["status"]] == ["running", "queued", "running"]
    svc.call("run.stop", {"id": second["id"]})
    assert svc.run(second["id"])["status"] == "stopped"


@pytest.mark.parametrize("outcome", [{"code": 1}, {"code": 0, "stopped": True}])
def test_registration_requires_review_and_never_starts_after_failure(chat, repo, monkeypatch, outcome):
    svc, events = chat
    path = svc.project_add(str(repo))["path"]
    svc.put("connected", {"t3": True})
    monkeypatch.setattr("engine.agents.argv", lambda *args, **kwargs: [sys.executable, "fake.py"])
    args = dict(project=path, prompt="@all summarize")
    review = svc.chat(args)
    assert review["kind"] == "remote" and "t3 project add" in review["text"]
    assert not svc.list_runs()
    run, = svc.chat(dict(args, remoteToken=review["token"]))["runs"]
    assert run["registering"] and run["cwd"] != path
    svc.call("pty.exit", dict(id=run["id"], **outcome))
    assert len([1 for name, _ in events if name == "pty.start"]) == 1
    assert svc.get_report(run["id"])["status"] == ("stopped" if outcome.get("stopped") else "failed")
