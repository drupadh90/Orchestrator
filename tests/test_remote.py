"""Exercise the real queue and HTTP codecs, replacing both network constructors."""
import io
import json
import threading
from queue import Queue
from unittest.mock import Mock

import pytest

from engine import projects, remote
from engine.models import Cancellation
from engine.service import Service


KEY = "test-token-for-remote"
PROMPT = "Summarise this Ω\nand {cwd}"


class Reply(io.BytesIO):
    def __init__(self, obj, status=200, mime="application/json", **headers):
        super().__init__(obj if isinstance(obj, bytes) else json.dumps(obj).encode())
        self.status = status
        self.headers = {"Content-Type": mime, **headers}

    def getheader(self, field, default=None):
        return self.headers.get(field, default)


@pytest.fixture
def wire(monkeypatch):
    replies, sent = [], []

    def connect(host, port, **kwargs):
        conn = Mock()

        def send(method, path, *, body, headers):
            sent.append((host, port, method, path, json.loads(body) if body else None, headers))
        conn.request.side_effect = send
        conn.getresponse.side_effect = lambda: replies.pop(0)
        return conn

    for kind in ("HTTPConnection", "HTTPSConnection"):
        monkeypatch.setattr(remote.client, kind, connect)
    return replies, sent


@pytest.fixture
def session(tmp_path):
    inbox, events = Queue(), []
    worker = Service(tmp_path / "state", lambda method, params: events.append((method, params)), inbox.put)
    yield worker, inbox, events
    worker.db.close()


def request(provider, model, emit=None, options=None):
    return remote.execute({"provider": provider, "model": model}, PROMPT,
                          "" if provider in remote.LOCAL else KEY, Cancellation(),
                          emit or (lambda _: None), {"id": "run", "test": False}, options or {})


@pytest.mark.parametrize("provider,model,host,port,path,model_id", [
    ("compatible", "https://example.invalid/proxy/v1/ | vendor/model",
     "example.invalid", None, "/proxy/v1/chat/completions", "vendor/model"),
    ("compatible-local", "http://127.0.0.1:8080/v1 | local",
     "127.0.0.1", 8080, "/v1/chat/completions", "local"),
    ("deepseek", "demo", "api.deepseek.com", None, "/chat/completions", "demo"),
])
def test_openai_compatible(wire, provider, model, host, port, path, model_id):
    replies, sent = wire
    replies.append(Reply({"choices": [{"message": {"content": "done"}}]}))
    assert request(provider, model) == "done"
    assert len(sent) == 1
    assert sent[0][:5] == (host, port, "POST", path, {
        "model": model_id, "messages": [{"role": "user", "content": PROMPT}], "stream": False,
    })
    assert sent[0][5].get("Authorization") == (None if provider in remote.LOCAL else "Bearer " + KEY)


@pytest.mark.parametrize("provider,model", [
    ("compatible", "http://example.invalid/v1 | model"),
    ("compatible", "https://example.invalid"),
    ("compatible-local", "https://example.invalid | model"),
    ("mcp-http", "https://example.invalid/mcp"),
    ("webhook", "https://user:pwd@example.invalid/"),
    ("webhook", "https://example.invalid/hook?token=abc"),
    ("webhook", "https://example.invalid/#secret"),
    ("webhook-local", "http://localhost.example.invalid/"),
    ("webhook", "file:///tmp/bot"),
])
def test_invalid_model_metadata_never_reaches_storage(session, provider, model):
    worker, _, events = session
    with pytest.raises(ValueError):
        worker.save_model(dict(provider=provider, name="Demo", model=model))
    assert worker.get("agents", {}) == {} and not events


def test_vault_scope_changes_on_import_and_local_model_never_requests_a_key(session, tmp_path, wire):
    worker, inbox, events = session
    item = worker.save_model(dict(provider="compatible", name="Reviewer", model="https://one.invalid/v1 | demo"))
    assert "edit-files" not in item["capabilities"]
    worker.put("connected", {"reviewer": True})
    config = tmp_path / "metadata.json"
    worker.call("config.export", {"path": str(config)})
    exported = config.read_text()
    assert item["credentialId"] not in exported
    config.write_text(exported.replace("one.invalid", "two.invalid"))
    worker.call("config.import", {"path": str(config), "confirmed": True})
    other = worker.agent("reviewer")
    assert item["credentialId"] != other["credentialId"] and not other["connected"]
    worker.call("agent.test", {"id": "reviewer"})
    credentials = [p for method, p in events if method == "credential"]
    assert len(credentials) == 1 and credentials[0]["agent"] == other["credentialId"]
    worker.call("credential.reply", {"request": credentials[0]["request"]})
    assert not wire[1]
    worker.save_model(dict(provider="compatible-local", name="Offline", model="http://localhost:8080/v1 | x"))
    wire[0].append(Reply({"choices": [{"message": {"content": "OK"}}]}))
    events.clear()
    worker.call("agent.test", {"id": "offline"})
    inbox.get(timeout=5)()
    assert worker.agent("offline")["connected"]
    assert not any(method == "credential" for method, _ in events)


@pytest.mark.parametrize("mime,payload", [
    ("application/json", b'{"result":"final"}'),
    ("application/x-ndjson", b'{"delta":"part"}\n{"result":"final"}\n'),
    ("text/event-stream; charset=utf-8",
     b': hello\r\nevent: progress\r\ndata: {"delta":\r\ndata: "part"}\r\n\r\ndata: {"result":"final"}\r\n\r\n'),
])
def test_webhook_plain_and_streaming(wire, mime, payload):
    replies, sent = wire
    replies.append(Reply(payload, mime=mime))
    chunks = []
    assert request("webhook", "https://example.invalid/task", chunks.append) == "final"
    assert chunks == ([] if mime == "application/json" else ["part"])
    assert sent[0][2:5] == ("POST", "/task", {"task": PROMPT, "id": "run", "test": False})
    assert sent[0][5]["Authorization"] == "Bearer " + KEY


def test_split_key_echo_is_removed_from_logs_reports_and_events(session, wire):
    worker, inbox, events = session
    worker.save_model(dict(name="Receiver", provider="webhook", model="https://example.invalid/task"))
    frames = [{"delta": "Starting " + KEY[:7]}, {"delta": KEY[7:] + "\n"}, {"result": KEY}]
    wire[0].append(Reply(b"".join(json.dumps(f).encode() + b"\n" for f in frames),
                         mime="application/x-ndjson"))
    run = worker.call("agent.test", {"id": "receiver"})
    worker.call("credential.reply", {"request": run["id"], "key": KEY})
    inbox.get(timeout=5)()
    report = worker.get_report(run["id"])
    assert report["status"] == "failed"  # Echoing a credential cannot pass the OK check.
    assert KEY not in json.dumps(events)
    assert KEY not in "\n".join(worker.db.iterdump())
    for artifact in worker.log(run).parent.iterdir():
        assert KEY.encode() not in artifact.read_bytes()


@pytest.mark.parametrize("status,body,mime", [
    (302, b"secret message", "application/json"),
    (401, b"secret message", "application/json"),
    (200, b"not JSON", "application/json"),
    (200, b'{"error":"secret message"}', "application/json"),
    (200, b'data: {"delta":"no result"}\n\n', "text/event-stream"),
    (200, b"x" * (remote.LIMIT + 1), "application/x-ndjson"),
])
def test_webhook_failures_are_bounded_and_do_not_follow_redirects(wire, status, body, mime):
    replies, sent = wire
    replies.append(Reply(body, status, mime, Location="https://elsewhere.invalid"))
    with pytest.raises(ValueError) as exc:
        request("webhook", "https://example.invalid/hook")
    assert len(sent) == 1 and "secret message" not in str(exc.value) and KEY not in str(exc.value)


def test_cross_origin_and_cancel_before_send(wire):
    cancel = Cancellation()
    url = "https://example.invalid/hook"
    transport = remote.Transport("webhook", url, KEY, cancel)
    for other in ("https://other.invalid", "https://example.invalid:9443", "http://example.invalid"):
        with pytest.raises(ValueError):
            transport("POST", other, {})
    cancel.set()
    with pytest.raises(ValueError):
        transport("POST", url, {})
    assert not wire[1]


@pytest.mark.parametrize("close_after_headers", [False, True])
def test_stop_disconnects_pending_response_and_ignores_late_completion(session, monkeypatch, close_after_headers):
    worker, inbox, _ = session
    reading, stopped = threading.Event(), threading.Event()
    conn = Mock()
    conn.sock.shutdown.side_effect = lambda _: stopped.set()

    class Blocked(Reply):
        def read(self, size):
            reading.set()
            if not stopped.wait(timeout=5):
                raise TimeoutError
            return super().read(size)

    def receive():
        # http.client drops the connection's socket reference for Connection: close
        # even while the response stream is still waiting for data from that socket.
        if close_after_headers:
            conn.sock = None
        return Blocked({"result": "OK"})

    conn.getresponse.side_effect = receive
    monkeypatch.setattr(remote.client, "HTTPConnection", Mock(return_value=conn))
    worker.save_model(dict(name="Receiver", provider="webhook-local", model="http://127.0.0.1:8080/task"))
    run = worker.call("agent.test", {"id": "receiver"})
    assert reading.wait(timeout=5)
    worker.call("run.stop", {"id": run["id"]})
    assert stopped.is_set()
    inbox.get(timeout=5)()
    assert worker.get_report(run["id"])["status"] == "stopped"
    assert not worker.agent("receiver")["connected"] and not worker.requests


def test_drop_in_http_adapter_wires_alias_and_revokes_connection_on_endpoint_change(tmp_path, wire):
    folder = tmp_path / "adapters"
    folder.mkdir()
    path = folder / "reviewer.json"
    manifest = dict(id="reviewer", name="Private Reviewer", aliases=["proofreader"], kind="http",
                    endpoint="http://127.0.0.1:3541/run", auth="none", capabilities=["chat", "reports"],
                    install=[], installUrl="https://example.invalid/install", template="", detect="",
                    version=[], stream="jsonl", extract="response", cancel="disconnect", status="fixture-tested",
                    notes="Fixture", source="https://example.invalid/docs", checked="2026-12-27")
    path.write_text(json.dumps(manifest))
    inbox = Queue()
    worker = Service(tmp_path, lambda *_: None, inbox.put)
    try:
        item = worker.agent("reviewer")
        assert "proofreader" in item["aliases"] and item["remoteAction"] and item["manifest"]
        assert item["provider"] == "webhook-local"
        wire[0].append(Reply({"result": "OK"}))
        worker.call("agent.test", {"id": "reviewer"})
        inbox.get(timeout=5)()
        assert worker.agent("reviewer")["connected"]
        assert wire[1][0][4]["test"] is True and "Authorization" not in wire[1][0][5]
        manifest["endpoint"] = "http://127.0.0.1:3542/task"
        path.write_text(json.dumps(manifest))
        worker.load_adapters()
        assert not worker.agent("reviewer")["connected"]
    finally:
        worker.db.close()


def test_http_mcp_session_and_streamed_tool_result(wire):
    replies, sent = wire
    version = "2025-11-25"
    replies.extend([
        Reply({"jsonrpc": "2.0", "id": 1, "result": {"protocolVersion": version,
               "capabilities": {"tools": {}}}}, **{"Mcp-Session-Id": "example-session"}),
        Reply(b"", 202),
        Reply({"jsonrpc": "2.0", "id": 3, "result": {"tools": [{"name": "review"}]}}),
        Reply(b'data: {"jsonrpc":"2.0","method":"notifications/progress","params":{"message":"running"}}\n\n'
              b'data: {"jsonrpc":"2.0","id":4,"result":{"content":[{"type":"text","text":"finished"}]}}\n\n',
              mime="text/event-stream"),
    ])
    chunks = []
    assert request("mcp-http", "https://example.invalid/mcp | review", chunks.append,
                   {"arguments": {"input": "{prompt}"}}) == "finished"
    assert chunks == ["running", "finished"]
    assert [s[4]["method"] for s in sent] == [
        "initialize", "notifications/initialized", "tools/list", "tools/call"]
    assert "id" not in sent[1][4]
    assert sent[-1][4]["params"]["arguments"] == {"input": PROMPT}
    for _, _, method, path, _, headers in sent[1:]:
        assert method == "POST" and path == "/mcp"
        assert headers["MCP-Protocol-Version"] == version
        assert headers["Mcp-Session-Id"] == "example-session"


def test_cloud_review_is_single_use_and_bound_to_target_and_task(session, wire, tmp_path):
    worker, inbox, events = session
    project = tmp_path / "example"
    project.mkdir()
    projects.git(project, "init", "-b", "main")
    projects.git(project, "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
                 "commit", "--allow-empty", "--no-gpg-sign", "-m", "Initial")
    path = worker.project_add(str(project))["path"]
    worker.save_model(dict(name="Delegate", provider="copilot-cloud", model="user/example@main"))
    worker.put("connected", {"delegate": True})
    with pytest.raises(ValueError):
        worker.save({"conductor": "delegate"})
    query = dict(prompt="@all check tests", project=path)
    first = worker.chat(query)
    assert first["kind"] == "remote" and "user/example@main" in first["text"]
    updated = worker.chat(dict(query, prompt="@all updated task", remoteToken=first["token"]))
    assert updated["kind"] == "remote" and updated["token"] != first["token"]
    worker.save_model(dict(id="delegate", name="Delegate", provider="copilot-cloud", model="user/other@main"))
    worker.put("connected", {"delegate": True})
    current = dict(query, prompt="@all updated task")
    review = worker.chat(dict(current, remoteToken=updated["token"]))
    assert review["kind"] == "remote" and "user/other@main" in review["text"]
    assert not worker.list_runs() and not wire[1] and not any(m == "credential" for m, _ in events)
    approved = dict(current, remoteToken=review["token"])
    run, = worker.chat(approved)["runs"]
    wire[0].append(Reply({"id": "abc", "state": "queued"}, 201))
    worker.call("credential.reply", {"request": run["id"], "key": KEY})
    inbox.get(timeout=5)()
    report = worker.get_report(run["id"])
    assert report["status"] == "submitted" and "Submitted" in report["summary"]
    assert report["files"] == [] and report["duration"] >= 0 and report["tests"] == ""
    assert worker.chat(approved)["kind"] == "remote"
    assert len(wire[1]) == 1 and wire[1][0][3] == "/agents/repos/user/other/tasks"
    assert not wire[1][0][4]["create_pull_request"]
