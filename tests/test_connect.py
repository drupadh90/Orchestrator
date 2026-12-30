"""Trust boundaries and transaction semantics for Connect. No accounts are required."""
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import threading

import pytest

from engine import agents, managed, registry, __version__
from engine.protocols import CLIENT
from engine.service import Service


@pytest.mark.parametrize("args", [
    "-y", "--yes-always", "--full-auto", "--force", "--allowedTools Bash",
    "--allow-dangerously-skip-permissions", "-c approval_policy=never",
    "--config approval-policy=never", "--permission-mode bypassPermissions",
])
def test_unsafe_options_rejected_even_in_custom_commands(args):
    with pytest.raises(ValueError):
        agents.validate("unrecognized " + args + " {prompt}")


@pytest.mark.parametrize("model", ["--force", "-y", "text --allowedTools Bash", "name\n--yes",
                                    "flag=approval_policy=never"])
def test_model_substitution_cannot_create_options(monkeypatch, model):
    monkeypatch.setattr(agents, "locate", lambda _: "/fixture")
    with pytest.raises(ValueError, match="model identifier"):
        agents.argv("unrecognized --model {model} {prompt}", "task", "folder", model)


def test_command_identity_and_probe_policy():
    with pytest.raises(ValueError, match="reviewed"):
        agents.validate("codex exec --cd {cwd} {prompt}")
    for field in ("install", "version", "login"):
        with pytest.raises(ValueError, match="Unreviewed"):
            registry.validate(dict(agents.BUILTINS["codex"], **{field: ["codex", "--changed"]}))
    assert CLIENT["version"] == __version__
    assert agents.BUILTINS["t3"]["cancel"] == "disconnect"
    assert "edit-files" not in agents.BUILTINS["auggie"]["capabilities"]


def test_environment_and_impostor(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "hidden")
    monkeypatch.setenv("ORCHESTRATOR_MCP_TOKEN", "hidden")
    monkeypatch.setenv("NODE_OPTIONS", "hidden")
    monkeypatch.setenv("CODEX_HOME", "specific")
    assert "hidden" not in agents.cli_environment({"CI": "1", "NODE_OPTIONS": "hidden"}).values()
    assert "CODEX_HOME" not in agents.cli_environment(tool="claude")
    assert agents.cli_environment(tool="codex")["CODEX_HOME"] == "specific"
    monkeypatch.setattr(agents, "locate", lambda _: "/example/codex")
    monkeypatch.setattr(agents, "_check", lambda *_: (0, "DifferentTool 1.2.3"))
    assert agents._probe(agents.BUILTINS["codex"])["status"] == "error"


def test_failed_scan_is_deduplicated_and_replaceable(tmp_path, monkeypatch):
    svc = Service(tmp_path, lambda *_: None)
    calls = []

    def failure():
        calls.append(1)
        raise OSError("unavailable")

    monkeypatch.setattr(agents, "detect", failure)
    svc.discover()
    for epoch in [10, 20]:
        svc.put("catalogV2", dict(svc.get("catalogV2"), time=epoch))
        monkeypatch.setattr("engine.discovery.time.time", lambda: epoch + 5)
        svc.discover()
    assert len(calls) == 3 and len(svc.adapter_errors) == 1
    monkeypatch.setattr(agents, "detect", lambda: [])
    svc.discover(refresh=True)
    assert not svc.adapter_errors and not svc.get("catalogV2")["failed"]


def test_unsaved_model_fetch_and_test_uses_one_request(tmp_path):
    paths = []
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            paths.append(self.path)
            assert not self.headers.get("Authorization")
            self.send_response(200)
            self.end_headers()
            self.wfile.write(json.dumps({"data": [{"id": "example"}, {"id": "example"},
                                                    {"id": "sk-secret0123456789"}]}).encode())

        def do_POST(self):
            paths.append(self.path)
            data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            assert data["model"] == "example" and not self.headers.get("Authorization")
            from engine.runs import TEST
            assert data["messages"] == [{"role": "user", "content": TEST}]
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'{"choices":[{"message":{"content":"OK"}}]}')

    svc = Service(tmp_path, lambda *_: None)
    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            endpoint = f"http://127.0.0.1:{server.server_port}/v1"
            profile = {"provider": "compatible-local", "model": endpoint}
            assert svc.call("agent.plan", dict(profile, action="model-list")) == {"models": ["example"]}
            profile["model"] += " | example"
            result = svc.call("agent.plan", dict(profile, action="model-test", confirmed=True))
            assert result["token"] and svc.get("agents") is None
            record = svc.call("agent.save", dict(profile, type="api", name="temporary"))
            receipt = dict(action="confirm-preview", token=result["token"], id=record["id"])
            assert svc.call("agent.plan", receipt)
            assert svc.agent(record["id"])["connected"]
            with pytest.raises(ValueError):
                svc.call("agent.plan", receipt)
            assert paths == ["/v1/models", "/v1/chat/completions"]
        finally:
            server.shutdown()
            thread.join(5)


def test_receipt_cannot_approve_different_target(tmp_path, monkeypatch):
    svc = Service(tmp_path, lambda *_: None)
    monkeypatch.setattr("engine.providers.preview", lambda _: {"message": "fixture result"})
    receipt = svc.call("agent.plan", dict(action="model-test", provider="compatible",
                       model="https://example.invalid/v1 | model", key="mock"))
    row = svc.call("agent.save", dict(name="Example", type="api", provider="compatible",
                   model="https://different.invalid/v1 | model"))
    with pytest.raises(ValueError):
        svc.call("agent.plan", dict(action="confirm-preview", token=receipt["token"], id=row["id"], key="mock"))
    assert not svc.agent(row["id"])["connected"]


def test_managed_install_rejects_corrupt_archive_and_preserves_modified_files(tmp_path, monkeypatch):
    package = managed.path_for(tmp_path)
    package.parent.mkdir(parents=True)
    (package.parent / managed.MARKER).write_text(managed.SHA256)
    package.write_bytes(b"original")
    digest = hashlib.sha256(b"original").hexdigest()
    monkeypatch.setattr(managed, "TREE", hashlib.sha256(("codex.exe:" + digest).encode()).hexdigest())
    assert managed.check_managed(package, "codex") == str(package)
    extra = package.with_name("user-file")
    extra.write_text("keep")
    with pytest.raises(ValueError):
        managed.check_managed(package, "codex")
    note = managed._replace(package, "uninstall", 0)
    assert "preserved" in note and not package.exists()
    assert next(package.parents[1].glob("codex-backup-*/user-file")).read_text() == "keep"

    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return None

        def geturl(self):
            return "https://example.invalid"

        def read(self, _):
            return b""

    monkeypatch.setattr(managed, "urlopen", lambda *a, **kw: Response())
    with pytest.raises(ValueError, match="SHA-256"):
        managed._download(tmp_path / "fake.zip", 0)


@pytest.mark.parametrize("reply", ["OK.", "ok", "not OK", "OK\nlogin required"])
def test_preview_requires_the_same_exact_reply_as_saved_checks(monkeypatch, reply):
    from engine import providers
    monkeypatch.setattr("engine.remote.execute", lambda *_: reply)
    with pytest.raises(ValueError, match="expected OK"):
        providers.preview(dict(provider="compatible-local", action="model-test", confirmed=True,
                               model="http://127.0.0.1:12345/v1 | test"))
