import json

import pytest

from engine.config import data_root
from engine.service import Service


@pytest.fixture
def worker(tmp_path, monkeypatch):
    monkeypatch.setattr("engine.agents.detect", lambda: [])
    service = Service(tmp_path / "home", lambda *_: None)
    yield service
    service.db.close()


def test_switch_and_reopen_dedicated_workspaces(worker, tmp_path):
    target = tmp_path / "alternate folder"
    target.mkdir()
    worker.save({"theme": "light"})
    result = worker.call("settings.location", {"path": str(target)})
    assert result["dataDir"] == str(target)
    assert result["theme"] == "dark"
    assert (worker.home / "workspace.sqlite3").exists()
    worker.save({"concurrency": 3})
    assert data_root(worker.home) == target
    restored = Service(worker.home, lambda *_: None)
    try:
        assert restored.settings()["concurrency"] == 3
    finally:
        restored.db.close()
    worker.call("settings.location", {"path": str(worker.home)})
    assert worker.settings()["theme"] == "light"
    worker.call("settings.location", {"path": str(target)})
    assert worker.settings()["concurrency"] == 3


def test_reject_active_and_unrelated_folders(worker, tmp_path):
    target = tmp_path / "other"
    target.mkdir()
    worker.requests["pending"] = object()
    with pytest.raises(ValueError, match="Finish"):
        worker.call("settings.location", {"path": str(target)})
    worker.requests.clear()
    worker.save_agent({"name": "Helper", "template": "bot {prompt}"})
    run = worker.create_run("helper")
    with pytest.raises(ValueError, match="Finish"):
        worker.call("settings.location", {"path": str(target)})
    worker.call("run.stop", {"id": run["id"]})
    (target / "notes.txt").write_text("keep")
    with pytest.raises(ValueError, match="empty folder"):
        worker.call("settings.location", {"path": str(target)})
    assert worker.root == worker.home
    assert (target / "notes.txt").read_text() == "keep"


def test_no_link_targets(worker, tmp_path, monkeypatch):
    path = tmp_path / "linked"
    path.mkdir()
    monkeypatch.setattr(type(path), "is_symlink", lambda self: self == path)
    with pytest.raises(ValueError, match="symbolic links"):
        worker.call("settings.location", {"path": str(path)})
    with pytest.raises(ValueError):
        worker.call("config.export", {"path": str(path / "under.json")})


def test_roundtrip_safe_metadata_only(worker, tmp_path):
    worker.save_agent({"name": "Helper", "template": "bot {prompt}", "env": {"DEBUG": "omit-me"}})
    worker.save_model({"name": "Model", "provider": "openai", "model": "demo"})
    worker.put("connected", {"model": True, "helper": True})
    worker.put("projects", ["private-path"])
    worker.save({"conductor": "model", "theme": "light", "concurrency": 3})
    file = tmp_path / "config.json"
    worker.call("config.export", {"path": str(file)})
    raw = file.read_text()
    for excluded in ("omit-me", "private-path", "env", "projects", "connected", "conductor", "dataDir"):
        assert excluded not in raw
    with pytest.raises(ValueError, match="existing file"):
        worker.call("config.export", {"path": str(file)})
    assert file.read_text() == raw
    with pytest.raises(ValueError, match="Confirm"):
        worker.call("config.import", {"path": str(file)})
    worker.save({"theme": "dark"})
    worker.call("config.import", {"path": str(file), "confirmed": True})
    assert worker.settings()["theme"] == "light"
    assert worker.settings()["conductor"] == ""
    assert worker.agent("helper")["template"] == "bot {prompt}"
    assert worker.agent("model")["provider"] == "openai"
    assert not worker.agent("model")["connected"]
    assert not worker.agent("helper")["connected"]


@pytest.mark.parametrize("extra", [
    {"env": {"TOKEN": "hidden"}}, {"key": "hidden"}, {"path": "arbitrary"},
    {"connected": True}, {"template": "bot --api-key value {prompt}"},
    {"template": "bot --dangerously-skip-permissions {prompt}"}, {"type": "cli"},
])
def test_import_is_strict_and_atomic(worker, tmp_path, extra):
    file = tmp_path / "config.json"
    agent = {"type": "custom", "name": "Local", "id": "local", "template": "bot {prompt}"}
    file.write_text(json.dumps({"version": 1, "settings": {"theme": "light"}, "agents": [agent | extra]}))
    with pytest.raises(ValueError):
        worker.call("config.import", {"path": str(file), "confirmed": True})
    assert worker.settings()["theme"] == "dark"
    assert not worker.get("agents")
