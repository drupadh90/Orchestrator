"""Offline transport and queue checks. Never use a real credential or bot URL."""
import io
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from queue import Queue
from threading import Event, Thread
from unittest.mock import Mock

import pytest

from engine import projects, remote, routing
from engine.models import Cancellation
from engine.service import Service


@pytest.fixture
def wire(monkeypatch):
    sent, replies = [], []

    def connect(host, port, **kwargs):
        connection = Mock()
        connection.request.side_effect = lambda method, path, body, headers: sent.append(
            (method, host, path, json.loads(body), headers["Authorization"]))
        connection.getresponse.side_effect = lambda: replies.pop(0)
        return connection

    monkeypatch.setattr(remote.client, "HTTPSConnection", connect)

    def respond(status, value):
        obj = io.BytesIO(json.dumps(value).encode())
        obj.status = status
        replies.append(obj)
    return sent, respond


@pytest.mark.parametrize("provider, label, endpoint", [
    ("grok-bot", "Grok Bot", "https://example.invalid/routines/fixture"),
    ("chatgpt-dots", "ChatGPT Dots", "https://example.invalid/ask"),
])
def test_bot_single_turn_queue_and_report(tmp_path, wire, provider, label, endpoint):
    sent, respond = wire
    inbox, events = Queue(), []
    svc = Service(tmp_path / "state", lambda *evt: events.append(evt), inbox.put)
    repo = tmp_path / "project"
    repo.mkdir()
    projects.git(repo, "init", "-b", "main")
    projects.git(repo, "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                 "commit", "--allow-empty", "--no-gpg-sign", "-m", "empty")
    path = svc.project_add(str(repo))["path"]
    record = svc.save_model(dict(name="Assistant", provider=provider, model=endpoint))
    assert not sent and record["remoteAction"] and "edit-files" not in record["capabilities"]
    assert record["credentialId"] != remote.enrich(dict(
        record, model=endpoint.replace("example.", "other.")))["credentialId"]
    token = "OFFLINE-FIXTURE-BEARER"
    grok = provider == "grok-bot"

    def finish(run, reply):
        respond(200, reply)
        svc.call("credential.reply", {"request": run["id"], "key": token})
        inbox.get(timeout=5)()
        result = svc.get_report(run["id"])
        assert result["status"] == ("submitted" if grok and not run["test"] else "succeeded"), result
        return result["summary"]

    if grok:
        with pytest.raises(ValueError, match="Confirm"):
            svc.call("agent.test", {"id": "assistant"})
        assert not sent and not svc.list_runs()
    check = svc.call("agent.test", {"id": "assistant", "confirmedWebhook": True})
    finish(check, {} if grok else {"subscribed": True})
    assert svc.agent("assistant")["connected"]
    if not grok:
        assert sent[0][3] == {"test": True}
    params = {"prompt": "@" + label + " what is 2 plus 2?", "project": path}
    plan = svc.chat(params)
    assert plan["kind"] == "remote" and len(sent) == 1
    run, = svc.chat(dict(params, remoteToken=plan["token"]))["runs"]
    assert run["cwd"] != path and run["branch"] and not run.get("goal")
    summary = finish(run, {"answer": "Four"})
    if grok:
        assert "HTTP 200" in summary and "Four" not in summary and "cannot recall" in summary
    else:
        assert summary == "Four"
    assert len(sent) == 2 and sent[-1][3]["task"] == "what is 2 plus 2?"
    assert sent[-1][:3] == ("POST", "example.invalid", remote.urlsplit(endpoint).path)
    assert sent[-1][4] == "Bearer " + token
    assert token not in json.dumps(events) + str(list(svc.db.iterdump()))
    assert not projects.git(repo, "status", "--porcelain")
    svc.db.close()


@pytest.mark.parametrize("url", ["http://localhost/hook", "https://server.invalid",
    "https://server.invalid/token?key=secret", "https://a:b@server.invalid/x", "https://invalid/x|secret"])
def test_bot_urls(url):
    for provider in ("grok-bot", "chatgpt-dots"):
        with pytest.raises(ValueError):
            remote.parts(provider, url)


@pytest.mark.parametrize("status", [201, 202, 204, 307, 401, 403, 429, 500])
def test_grok_webhook_accepts_only_documented_status(wire, status):
    sent, respond = wire
    respond(status, {"private": "hidden"})
    with pytest.raises(ValueError, match=f"HTTP {status}") as exc:
        remote.execute({"provider": "grok-bot", "model": "https://example.invalid/hook"},
                       "Hi", "fixture", Cancellation(), None, {"test": True, "id": "1"}, {})
    assert "hidden" not in str(exc.value) and len(sent) == 1


@pytest.mark.parametrize("provider", ["chatgpt-dots", "grok-bot"])
def test_cancel_or_no_key_sends_nothing(wire, provider):
    for key in ("", "fixture"):
        cancel = Cancellation()
        if key:
            cancel.set()
        with pytest.raises(ValueError):
            remote.execute({"provider": provider, "model": "https://example.invalid/ask"},
                           "hello", key, cancel, None, {"test": True, "id": "1"}, {})
    assert not wire[0]


@pytest.mark.parametrize("name", ["Claude Duet", "Grok BOT", "grok-bot", "ChatGPT Dots"])
def test_product_names_never_select_a_different_coding_agent(name):
    agents = [{"id": "grok", "name": "Grok Build"}, {"id": "claude", "name": "Claude Code"}]
    for command in ("@" + name + " hi", "tell " + name + " to hi", "ask " + name + " hi",
                    "get " + name + " to hi"):
        with pytest.raises(ValueError):
            routing.route(command, agents)
    assert routing.route("@grok build something", agents)["agent"] == "grok"


@pytest.mark.parametrize("provider", ["chatgpt-dots", "grok-bot"])
@pytest.mark.parametrize("cancel", [True, False])
def test_loopback_stop_or_delayed_reply_without_duplicate_delivery(monkeypatch, provider, cancel):
    entered, release = Event(), Event()
    requests, failures, results = [], [], []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            requests.append(self.rfile.read(int(self.headers["Content-Length"])))
            entered.set()
            if cancel:
                release.wait(8)
                return
            release.wait(0.5)
            self.send_response(200)
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(b'{"answer":"Four"}')

        def log_message(self, *_):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        def connect(host, port, **kwargs):
            assert host == "bridge.invalid"
            return remote.client.HTTPConnection(*server.server_address, timeout=8)
        monkeypatch.setattr(remote.client, "HTTPSConnection", connect)
        stop = Cancellation()

        def worker():
            try:
                results.append(remote.execute({"provider": provider, "model": "https://bridge.invalid/ask"},
                                              "hello", "fixture", stop, None, {"test": False, "id": "1"}, {}))
            except ValueError as exc:
                failures.append(exc)

        thread = Thread(target=server.serve_forever, daemon=True)
        request = Thread(target=worker, daemon=True)
        thread.start()
        request.start()
        try:
            assert entered.wait(5)
            if cancel:
                stop.set()
            request.join(3)
            assert not request.is_alive() and len(requests) == 1
            if cancel:
                assert len(failures) == 1 and not results
            else:
                assert not failures and len(results) == 1
                assert ("Four" if provider == "chatgpt-dots" else "HTTP 200") in results[0]
        finally:
            release.set()
            server.shutdown()
            thread.join(5)
