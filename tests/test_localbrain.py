"""Offline download, loopback streaming, cancellation and process lifecycle tests."""
import hashlib
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
import subprocess
import sys
import threading
from types import SimpleNamespace
import zipfile

import pytest

from engine import brainassets as assets, localbrain as local
from engine.planning import instruction


DATA = b"gguf-test-bytes"


@pytest.fixture
def origin(tmp_path):
    requests = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            offset = self.headers.get("Range")
            requests.append(offset)
            start = int(offset[6:-1]) if offset and self.path != "/restart" else 0
            self.send_response(206 if start else 200)
            if start and self.path != "/malformed":
                self.send_header("Content-Range", f"bytes {start}-{len(DATA)-1}/{len(DATA)}")
            body = DATA[start:]
            if self.path == "/cut":
                body = body[:4]
            self.end_headers()
            self.wfile.write(body)

    server = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
    thread.start()
    asset = dict(size=len(DATA), sha256=hashlib.sha256(DATA).hexdigest(), file="model.gguf",
                 url=f"http://127.0.0.1:{server.server_port}")
    try:
        yield asset, tmp_path / asset["file"], tmp_path / "model.gguf.part", requests
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


@pytest.mark.parametrize("suffix", ["/resume", "/restart"])
def test_interruption_then_resume_or_full_restart(origin, suffix):
    asset, path, partial, requests = origin
    progress = []
    with pytest.raises(ValueError, match="interrupted"):
        assets.fetch(path.parent, dict(asset, url=asset["url"]+"/cut"), progress.append, lambda: None)
    assert not path.exists() and partial.read_bytes() == DATA[:4]
    assets.fetch(path.parent, dict(asset, url=asset["url"]+suffix), progress.append, lambda: None)
    assert requests == [None, "bytes=4-"] and progress[-1] == len(DATA)
    assert not partial.exists() and path.read_bytes() == DATA
    assets.fetch(path.parent, asset, progress.append, lambda: None)
    assert len(requests) == 2  # Recheck the digest instead of re-downloading.


def test_bad_range_or_disk_shortage_prevents_install(origin, monkeypatch):
    asset, path, partial, requests = origin
    partial.write_bytes(DATA[:3])
    with pytest.raises(ValueError, match="range"):
        assets.fetch(path.parent, dict(asset, url=asset["url"]+"/malformed"), print, lambda: None)
    monkeypatch.setattr(assets.shutil, "disk_usage", lambda _: SimpleNamespace(free=0))
    with pytest.raises(ValueError, match="space"):
        assets.fetch(path.parent, asset, print, lambda: None)
    assert partial.read_bytes() == DATA[:3] and not path.exists() and requests == ["bytes=3-"]


def test_mismatched_hash_never_installs(origin):
    asset, path, partial, _ = origin
    with pytest.raises(ValueError, match="SHA256"):
        assets.fetch(path.parent, dict(asset, sha256="0"*64), print, lambda: None)
    assert not path.exists() and not partial.exists()


def test_download_manager_progress_pause_and_delete(origin, monkeypatch):
    asset, path, _, _ = origin
    states = []
    brain = local.LocalBrain(path.parent, lambda m, p: states.append((m, p)))
    model = dict(local.TIERS["low"], **asset)
    monkeypatch.setitem(local.TIERS, "low", model)
    brain._stop = threading.Event()
    brain._stop.set()
    brain._download([("low", model)], brain._stop)
    assert brain.download["done"] and "paused" in brain.download["error"]
    brain._download([("low", model)], threading.Event())
    assert brain.download["received"] == len(DATA) and not brain.download["error"]
    assert any(m == "brain.progress" and p["done"] for m, p in states)
    assert brain.status()["tiers"][0]["installed"]
    saved = brain.folder / path.name
    assert saved.stat().st_size == len(DATA)
    assert not brain.manage(dict(action="delete", tier="low"))["tiers"][0]["installed"]
    assert not saved.exists()
    with pytest.raises(ValueError):
        brain.manage({"action": "delete", "tier": "../outside"})


@pytest.fixture
def managed(tmp_path, monkeypatch):
    brain = local.LocalBrain(tmp_path, lambda *_: None)
    brain.folder.mkdir()
    for tier, model in list(local.TIERS.items()):
        (brain.folder / model["file"]).write_bytes(DATA)
        monkeypatch.setitem(local.TIERS, tier, dict(model, size=len(DATA), sha256=hashlib.sha256(DATA).hexdigest()))
    archive = brain.folder / local.RUNTIME["file"]
    with zipfile.ZipFile(archive, "w") as bundle:
        bundle.writestr("llama-server.exe", b"inert test")
    monkeypatch.setitem(local.RUNTIME, "size", archive.stat().st_size)
    monkeypatch.setitem(local.RUNTIME, "sha256", hashlib.sha256(archive.read_bytes()).hexdigest())
    monkeypatch.setenv("ORCHESTRATOR_MCP_TOKEN", "do-not-pass")
    popen = subprocess.Popen
    fixture = Path(__file__).resolve().parent / "fixtures" / "brain_server.py"

    def start(argv, **options):
        assert Path(argv[0]).name == "llama-server.exe"
        return popen([sys.executable, "-I", str(fixture), *argv[1:]], **options)

    monkeypatch.setattr(subprocess, "Popen", start)
    try:
        yield brain
    finally:
        brain.close()


def test_start_stream_switch_and_retire(managed):
    parts = []
    command = instruction("What is running?", {"connected": {"a": "chat"}})
    reply = managed.generate("low", command, 15, parts.append)
    assert reply == "".join(parts) == '{"action":"check_status"}' and len(parts) == 2
    first = managed.server.proc
    managed.generate("low", command, 15, parts.append)
    assert managed.server.proc is first
    managed.generate("balanced", command, 15, parts.append, idle=0.2)
    second = managed.server.proc
    assert first.poll() is not None and managed.status()["model"] == "balanced"
    second.wait(timeout=5)
    assert not managed.status()["awake"] and managed.status()["usedMiB"] == 0


def test_runtime_rechecks_every_executable_and_rejects_unexpected_dll(managed):
    runtime = local._runtime(managed.folder, lambda: None)
    unexpected = runtime / "extra.dll"
    unexpected.write_bytes(b"untrusted")
    with pytest.raises(ValueError, match="changed"):
        local._runtime(managed.folder, lambda: None)
    unexpected.unlink()
    (runtime / "llama-server.exe").write_bytes(b"untrusted")
    with pytest.raises(ValueError, match="changed"):
        local._runtime(managed.folder, lambda: None)


def test_generation_deadline_terminates_slow_server(managed):
    managed.generate("low", "ready", 15, lambda _: None)
    proc = managed.server.proc
    with pytest.raises(TimeoutError):
        managed.generate("low", "hang", 0.3, lambda _: None)
    assert proc.poll() is not None and not managed.status()["awake"]


def test_manual_stop_interrupts_server_and_preserves_model(managed):
    ready, errors = threading.Event(), []

    def infer():
        try:
            managed.generate("low", "hang", 40, lambda _: ready.set())
        except Exception as exc:
            errors.append(exc)

    thread = threading.Thread(target=infer, daemon=True)
    thread.start()
    assert ready.wait(15)
    proc = managed.server.proc
    managed.manage({"action": "unload"})
    thread.join(timeout=5)
    assert not thread.is_alive() and errors and proc.poll() is not None
    assert managed.status()["tiers"][0]["installed"]


def test_truncated_reply_and_invalid_files_do_not_leave_a_server(managed):
    with pytest.raises(ValueError, match="Incomplete"):
        managed.generate("low", "truncated", 15, lambda *_: None)
    assert not managed.status()["awake"]
    archive = managed.folder / local.RUNTIME["file"]
    archive.write_bytes(b"x" * archive.stat().st_size)
    with pytest.raises(ValueError, match="runtime"):
        managed.generate("low", "prompt", 15, lambda *_: None)
    (managed.folder / local.TIERS["low"]["file"]).write_bytes(b"x" * len(DATA))
    with pytest.raises(ValueError, match="corrupt"):
        managed.generate("low", "prompt", 15, lambda *_: None)
    assert not managed.status()["awake"] and not list(managed.folder.glob(".llama-*"))
