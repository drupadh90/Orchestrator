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
    bad, = path.parent.glob("model.gguf.part.*.quarantine")
    assert bad.read_bytes() == DATA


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


def test_runtime_rebuilds_from_verified_archive_and_quarantines_unknown_files(managed):
    runtime = local._runtime(managed.folder, lambda: None)
    unexpected = runtime / "extra.dll"
    unexpected.write_bytes(b"untrusted")
    assert not local._runtime_ok(managed.folder)
    assert local._runtime(managed.folder, lambda: None) == runtime
    assert local._runtime_ok(managed.folder) and not unexpected.exists()
    assert any((p / "extra.dll").exists() for p in managed.folder.glob(".previous-runtime-*"))
    exe = runtime / "llama-server.exe"
    exe.write_bytes(b"untrusted")
    assert not local._runtime_ok(managed.folder)
    local._runtime(managed.folder, lambda: None)
    assert exe.read_bytes() == b"inert test"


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
    assert not managed.status()["error"]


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


def test_digest_recheck_when_same_size_content_changes(origin, monkeypatch):
    asset, path, _, _ = origin
    path.write_bytes(DATA)
    assert assets.cached(path, asset) is None
    assert assets.verified(path, asset) and assets.cached(path, asset)
    with monkeypatch.context() as changes:
        changes.setattr(assets.hashlib, "sha256", lambda: pytest.fail("rehash"))
        assert assets.verified(path, asset)
    import os
    last = path.stat().st_mtime
    path.write_bytes(b"x" * len(DATA))
    os.utime(path, (last, last + 3))
    assert assets.cached(path, asset) is None
    assert not assets.verified(path, asset) and assets.cached(path, asset) is False


@pytest.mark.parametrize("prefix", [0, 4, len(DATA)])
def test_quarantined_partial_is_never_resumed(tmp_path, monkeypatch, prefix):
    asset = dict(size=len(DATA), sha256=hashlib.sha256(DATA).hexdigest(), file="model.gguf", url="fixture")
    path, part = tmp_path / asset["file"], tmp_path / "model.gguf.part"
    corrupt = b"!" + DATA[1:]
    path.write_bytes(b"previous model")
    part.write_bytes(corrupt[:prefix])
    offsets = []

    def stream(_, start, check):
        offsets.append(start)
        if start:
            yield 206, {"Content-Range": f"bytes {start}-{len(DATA)-1}/{len(DATA)}"}
        else:
            yield 200, {}
        yield (DATA if prefix == len(DATA) or len(offsets) > 1 else corrupt)[start:]

    monkeypatch.setattr(assets, "_stream", stream)
    with pytest.raises(ValueError, match="SHA256 mismatch. Quarantined"):
        assets.fetch(tmp_path, asset, lambda _: None, lambda: None)
    bad, = tmp_path.glob("model.gguf.part.*.quarantine")
    assert bad.read_bytes() == corrupt and not part.exists()
    assert path.read_bytes() == b"previous model"
    assets.fetch(tmp_path, asset, lambda _: None, lambda: None)
    assert offsets == ([0] if prefix == len(DATA) else [prefix, 0])
    assert path.read_bytes() == DATA and bad.read_bytes() == corrupt


def test_explicit_repair_rehashes_installed_model_before_replacement(tmp_path, monkeypatch):
    asset = dict(size=len(DATA), sha256=hashlib.sha256(DATA).hexdigest(), file="model.gguf", url="fixture")
    path = tmp_path / asset["file"]
    path.write_bytes(DATA)
    assert assets.verified(path, asset)
    offsets = []

    def stream(_, start, check):
        offsets.append(start)
        yield 200, {}
        yield DATA

    monkeypatch.setattr(assets, "_stream", stream)
    assets.fetch(tmp_path, asset, lambda _: None, lambda: None)
    assert not offsets
    path.write_bytes(b"!" + DATA[1:])
    # Simulate cached success for the same file identity and timestamps.
    monkeypatch.setitem(assets._digests, path, (assets.stamp(path), asset["sha256"], True))
    assert assets.cached(path, asset)
    assets.fetch(tmp_path, asset, lambda _: None, lambda: None)
    assert offsets == [0] and path.read_bytes() == DATA


def test_pause_interrupts_blocked_network_read(monkeypatch, origin):
    asset, path, _, _ = origin
    pending, release, stop = threading.Event(), threading.Event(), threading.Event()

    def blocked(url, offset):
        pending.set()
        release.wait(10)
        raise TimeoutError()

    monkeypatch.setattr(assets, "_response", blocked)
    brain = local.LocalBrain(path.parent, lambda *_: None)
    brain._stop = stop
    worker = threading.Thread(target=brain._download, args=([("low", asset)], stop))
    worker.start()
    try:
        assert pending.wait(5)
        brain.manage(dict(action="pause"))
        worker.join(timeout=2)
        assert not worker.is_alive() and brain.download["phase"] == "paused"
        assert not path.exists()
    finally:
        release.set()
        brain.close()


def test_transient_download_errors_retry_five_times_without_progress_regression(origin, monkeypatch):
    asset, path, _, _ = origin
    history, waits = [], []
    brain = local.LocalBrain(path.parent, lambda name, data: history.append(data) if name == "brain.progress" else None)
    stop = threading.Event()
    monkeypatch.setattr(stop, "wait", waits.append)

    def fail(_, model, progress, check):
        progress(model["size"] - len(waits))
        raise TimeoutError("transfer timed out")

    monkeypatch.setattr(local, "fetch", fail)
    brain._download([("low", asset)], stop)
    assert waits == [1, 2, 4, 8, 16]
    assert [d["received"] for d in history] == sorted(d["received"] for d in history)
    assert "transfer timed out" in brain.download["error"]
    assert "transfer timed out" in (brain.folder / "brain.log").read_text()
    assert brain.download["phase"] == "failed" and brain.download["done"]


def test_context_budget_trims_history_before_user_message(managed):
    context = {"connected": {"a": ["chat"], "b": ["chat"]}, "conversation": [["user", "x" * 5000]]}
    prompt = instruction("Plan a test", context)
    assert managed.generate("low", prompt, 15, lambda _: None) == '{"action":"check_status"}'
    with pytest.raises(ValueError, match="after trimming history"):
        managed.generate("low", instruction("x" * 3000, context), 15, lambda _: None)
    assert "2048" in managed.status()["error"]
    assert "2048" in (managed.folder / "brain.log").read_text()


def test_unaddressed_plans_permit_connected_agents():
    payload = local._plan_payload(instruction("Plan a migration", {"connected": {"ax": [], "by": []}}))
    variants = payload["response_format"]["schema"]["oneOf"]
    route = next(s["properties"] for s in variants if s["properties"]["action"]["const"] == "route_task")
    assert route["agent"]["enum"] == ["ax", "by"]


def test_download_state_restored_across_worker_restart(origin):
    asset, path, _, _ = origin
    brain = local.LocalBrain(path.parent, lambda *_: None)
    brain.folder.mkdir()
    part = brain.folder / (local.TIERS["low"]["file"] + ".part")
    part.write_bytes(DATA)
    status = brain.status()
    assert status["download"]["tier"] == "low" and status["download"]["phase"] == "paused"
    assert status["download"]["received"] == len(DATA)
    brain.manage({"action": "cancel"})
    assert not part.exists() and brain.status()["download"] is None


def test_log_redaction(tmp_path):
    local._log(tmp_path, "Failure: https://example.invalid/path?token=secret")
    local._log(tmp_path, "prompt: private input")
    local._log(tmp_path, "Authorization: Bearer token")
    data = (tmp_path / "brain.log").read_text()
    assert not any(s in data for s in ("secret", "private input", "Bearer", "example.invalid"))


def test_crash_surfaces_stderr_exit_and_retry(managed):
    with pytest.raises((OSError, ValueError)):
        managed.generate("low", "crash", 15, lambda _: None)
    error = managed.status()["error"]
    assert "failed to allocate tensors" in error
    assert "llama-server exit 17" in error
    assert "failed to allocate tensors" in (managed.folder / "brain.log").read_text(encoding="utf-8")
    managed.generate("low", "ready", 15, lambda _: None)
    assert not managed.status()["error"]


def test_verified_runtime_repair_avoids_repeated_backup(managed):
    local._runtime(managed.folder, lambda: None)
    local._runtime(managed.folder, lambda: None, force=True)
    assert not list(managed.folder.glob(".previous-runtime-*"))
