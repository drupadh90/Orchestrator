from pathlib import Path

import pytest

from test_chat import repo, chat, git


def complete(svc, run, body):
    current = svc.run(run["id"])
    (Path(current["cwd"]) / "new.txt").write_text(body)
    svc.log(run).write_text("2 passed in 0.1s\nFinal answer: " + body)
    svc.call("pty.exit", {"id": run["id"], "code": 0})


def test_review_and_keep(chat, repo):
    svc, events = chat
    path = svc.project_add(str(repo))["path"]
    request = {"prompt": "@all improve", "project": path}
    plan = svc.chat(request)
    assert plan["kind"] == "plan" and not svc.list_runs()
    first, second = svc.chat(dict(request, planToken=plan["token"]))["runs"]
    complete(svc, first, "version-one")
    complete(svc, second, "version-two")
    key = first["id"]
    report = svc.get_report(key)
    assert "new.txt" in report["files"]
    assert svc.history({"query": first["taskId"]})["more"] is False
    assert len(svc.history({"query": first["taskId"]})["reports"]) == 2
    assert len(svc.history({"query": "version-two"})["reports"]) == 1
    assert len(svc.summary_rows({"agent": "one", "today": True})) == 1
    args = {"id": key, "action": "keep", "confirmed": True, "token": "unseen"}
    with pytest.raises(ValueError):
        svc.action(args)
    view = svc.diff(key)
    assert view["canKeep"] and "version-one" in view["diff"]
    args["token"] = view["token"]
    with pytest.raises(ValueError):
        svc.action(dict(args, confirmed=False))
    svc.action(args)
    assert (repo / "new.txt").read_text() == "version-one"
    assert not git(repo, "status", "--short")
    assert svc.get_report(second["id"])["disposition"] == "archived"
    assert Path(svc.run(second["id"])["cwd"]).is_dir()


def test_search_and_recovery(chat, repo):
    svc, _ = chat
    path = svc.project_add(str(repo))["path"]
    run = svc.chat({"prompt": "@one inspect", "project": path})["runs"][0]
    svc.db.close()
    recovered = type(svc)(svc.root, lambda *_: None)
    assert recovered.get_report(run["id"])["status"] == "failed"
    assert recovered.history({"query": "interrupted"})["runs"][0]["id"] == run["id"]
