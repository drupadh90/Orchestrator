import json
from queue import Queue

import pytest

from engine import providers
from engine.service import Service


@pytest.fixture
def smart(monkeypatch, tmp_path):
    monkeypatch.setattr("engine.agents.detect", lambda: [])
    inbox, events = Queue(), []
    engine = Service(tmp_path, lambda m, p: events.append((m, p)), inbox.put)
    item = engine.call("agent.save", dict(name="Advisor", type="api", model="example", provider="openai"))
    assert "key" not in item and not engine.requests
    return engine, inbox, events


def test_interactive_conductor_no_secrets(smart, monkeypatch):
    engine, inbox, events = smart
    responses = iter(["OK", '{"agent":"advisor","task":"review code"}', "model summary"])
    monkeypatch.setattr(providers, "generate", lambda *args: next(responses))

    def unlock():
        request = [p for m, p in events if m == "credential"][-1]
        params = {"request": request["request"], "key": "test-secret-code"}
        engine.call("credential.reply", params)
        assert "key" not in params
        inbox.get(timeout=5)()

    run = engine.call("agent.test", {"id": "advisor"})
    assert run["status"] == "running"
    unlock()
    assert engine.agent("advisor")["connected"]
    engine.save({"conductor": "advisor"})
    proposal = engine.call("chat", dict(prompt="have this reviewed"))
    unlock()
    assert proposal.result()["agent"] == "advisor"
    assert proposal.result()["kind"] == "propose"
    assert len(engine.list_runs()) == 1
    row = engine.get_report(run["id"])
    engine.set_report(dict(row, test=False))
    future = engine.call("reports.summary", {})
    unlock()
    assert future.result() == engine.summary({})  # ungrounded prose is discarded
    assert f"[{run['id']}]" in future.result()
    for ids in (["invented"], [run["id"], run["id"]], [run["id"]]):
        monkeypatch.setattr(providers, "generate", lambda *args: json.dumps(ids))
        future = engine.call("reports.summary", {})
        unlock()
        if ids == [run["id"]]:
            assert future.result().startswith(f"Suggested review order\n@advisor [{run['id']}]")
            assert future.result().endswith(engine.summary({}))
        else:
            assert future.result() == engine.summary({})
    assert "test-secret-code" not in json.dumps(events)
    assert "test-secret-code" not in "\n".join(engine.db.iterdump())
    assert engine.log(run).read_text() == "OK"


def test_no_key_and_stop(smart):
    engine, _, events = smart
    run = engine.control("agent.test", {"id": "advisor"})
    engine.call("credential.reply", {"request": run["id"]})
    assert engine.run(run["id"])["status"] == "failed"
    other = engine.control("agent.test", {"id": "advisor"})
    engine.control("run.stop", {"id": other["id"]})
    assert engine.run(other["id"])["status"] == "stopped"
    assert not engine.requests


def test_local_ollama_no_vault_and_failed_smart_route(smart, monkeypatch):
    engine, inbox, events = smart
    replies = iter(["OK", '{"agent":"all","task":"unknown"}'])
    monkeypatch.setattr(providers, "generate", lambda *args: next(replies))
    engine.save_model(dict(type="api", provider="ollama", name="Local", model="local"))
    engine.control("agent.test", {"id": "local"})
    inbox.get(timeout=5)()
    engine.save({"conductor": "local"})
    result = engine.chat({"prompt": "explain"})
    inbox.get(timeout=5)()
    assert result.result()["kind"] == "pick"
    assert not any(m == "credential" for m, p in events)
    with pytest.raises(ValueError):
        engine.save_model(dict(type="api", name="unsafe", provider="openai", model="m", key="value"))
