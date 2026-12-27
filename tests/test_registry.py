import json
from pathlib import Path
from queue import Queue
import sys

import pytest

from engine import agents, registry
from engine.routing import route
from engine.service import Service
from scripts import agents as matrix


def test_generated_matrix_matches_every_manifest():
    assert not agents.ERRORS
    assert set(agents.BUILTINS) == {p.stem for p in registry.BUILTINS.glob("*.json")}
    assert matrix.TARGET.read_text(encoding="utf-8") == matrix.render()


def test_aliases_route_and_unknowns_suggest_ids(tmp_path):
    svc = Service(tmp_path, lambda *_: None)
    svc.save_model(dict(name="Planner", provider="deepseek", model="example"))
    catalog = svc.catalog()
    for row in catalog:
        for name in [row["id"], row["name"], *row.get("aliases", [])]:
            for command in ("@" + name + " help", "tell " + name + " to help", "ask " + name + " help"):
                assert route(command, catalog) == {"kind": "task", "agent": row["id"], "task": "help"}
    assert route("@deepseek help", catalog)["agent"] == "planner"
    with pytest.raises(ValueError, match="@codex"):
        route("@codx help", catalog)


def test_first_boot_does_not_block_on_probes_and_cache_expires(tmp_path, monkeypatch):
    pending, calls = Queue(), []
    row = agents.entry(agents.BUILTINS["codex"]) | dict(status="detected", path="/fake")
    monkeypatch.setattr(agents, "detect", lambda: calls.append(1) or [row])
    svc = Service(tmp_path, lambda *_: None, pending.put)
    svc.call("prepare", {})
    assert not calls
    assert svc.call("bootstrap", {})["agents"][0]["status"] == "scanning"
    pending.get(timeout=5)()
    assert svc.agent("codex")["status"] == "detected"
    svc.db.close()
    svc = Service(tmp_path, lambda *_: None, pending.put)
    svc.call("bootstrap", {})
    assert calls == [1]
    svc.put("catalogV2", svc.get("catalogV2") | {"time": 0})
    svc.call("bootstrap", {})
    pending.get(timeout=5)()
    svc.call("bootstrap", {"rescan": True})
    assert len(calls) == 3


def test_installation_requires_matching_single_use_confirmation(tmp_path, monkeypatch):
    events = []
    svc = Service(tmp_path, lambda method, body: events.append((method, body)))
    row = agents.entry(agents.BUILTINS["codex"]) | {"status": "not installed"}
    monkeypatch.setattr(agents, "detect", lambda: [row])
    monkeypatch.setattr(agents, "locate", lambda name: None)
    cmd = [sys.executable, "never-executed.py"]
    monkeypatch.setattr(agents, "install_command", lambda _: cmd)
    svc.discover()
    plan = svc.call("agent.plan", {"id": "codex"})
    assert plan["command"] == agents.BUILTINS["codex"]["install"]
    with pytest.raises(ValueError):
        svc.call("agent.install", {"id": "codex", "token": plan["token"]})
    assert not svc.list_runs()
    plan = svc.call("agent.plan", {"id": "codex"})
    data = dict(id="codex", confirmed=True, token=plan["token"], argv=["evil"])
    run = svc.call("agent.install", data)
    assert run["install"] and run["status"] == "running"
    spec, = [v for method, v in events if method == "pty.start"]
    assert spec["argv"] == cmd
    with pytest.raises(ValueError):
        svc.call("agent.install", data)
    Path(spec["log"]).write_text("Installed")
    svc.call("pty.exit", dict(id=run["id"], code=0))
    assert svc.get_report(run["id"])["status"] == "succeeded"
    assert not svc.agent("codex")["connected"]


def example():
    return agents.BUILTINS["agy"] | dict(id="example", name="Example", aliases=["ex"],
        detect="example", version=["example", "--version"], template="example {prompt}", install=[])


@pytest.mark.parametrize("changes", [
    {"id": "all"}, {"version": ["example", "--delete"]}, {"install": ["unsafe"]},
    {"template": "example --dangerously-skip-permissions {prompt}"}, {"aliases": 1},
    {"template": "example --api-key test-secret {prompt}"}, {"kind": "broken"},
    {"template": "example {model} {prompt}"}, {"checked": "yesterday"}, {"source": "http://invalid"},
    {"register": "example project add {cwd}"},
    {"login": ["example", "login"]}, {"capabilities": ["unrecognized"]},
])
def test_invalid_user_profile_produces_one_error(tmp_path, changes):
    folder = tmp_path / "adapters"
    folder.mkdir()
    (folder / "bad.json").write_text(json.dumps(example() | changes))
    svc = Service(tmp_path, lambda *_: None)
    assert len(svc.adapter_errors) == 1
    assert "bad.json" in svc.adapter_errors[0] and "test-secret" not in svc.adapter_errors[0]
    assert svc.agent("codex") and "example" not in svc.manifests
    with pytest.raises(ValueError):
        svc.call("agent.test", {"id": "!invalid-0"})


def test_drop_in_rescan_and_no_stale_permissions(tmp_path, monkeypatch):
    monkeypatch.setattr(agents, "detect", lambda items: [agents.entry(items["example"]) | {"status": "detected"}])
    svc = Service(tmp_path, lambda *_: None)
    folder = tmp_path / "adapters"
    folder.mkdir()
    (folder / "malformed.json").write_text("{")
    (folder / "example.json").write_text(json.dumps(example()))
    svc.call("bootstrap", {"rescan": True})
    assert len(svc.adapter_errors) == 1
    assert route("@ex explain", svc.catalog())["agent"] == "example"
    svc.put("connected", {"example": True})
    (folder / "example.json").write_text(json.dumps(example() | {"template": "example run {prompt}"}))
    svc.call("bootstrap", {"rescan": True})
    assert not svc.agent("example")["connected"]


def test_mcp_connect_discovers_without_side_effects():
    from engine.protocols import call_mcp
    calls = []
    def rpc(method, params, notify=False):
        calls.append(method)
        return {"initialize": {"protocolVersion": "2025-11-25", "capabilities": {"tools": {}}},
                "notifications/initialized": None, "tools/list": {"tools": [{"name": "editor"}]}}[method]
    assert call_mcp(rpc, "test", "", {"discoverOnly": True}, print) == "OK"
    assert calls == ["initialize", "notifications/initialized", "tools/list"]
