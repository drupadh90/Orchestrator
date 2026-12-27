"""MCP bridge contracts. PTY launches are captured, never forwarded to a CLI."""
from io import BytesIO
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
from threading import Timer

import pytest

from engine import agents, projects
from engine.mcp_server import Session
from engine.service import Service
from scripts import mcp_server as stdio


@pytest.fixture
def project(tmp_path, monkeypatch):
    folder = tmp_path / "repository"
    folder.mkdir()
    projects.git(folder, "init", "-b", "main")
    projects.git(folder, "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                 "commit", "--allow-empty", "-m", "base", "--no-gpg-sign")
    events = []
    service = Service(tmp_path / "state", lambda *event: events.append(event))
    path = service.project_add(str(folder))["path"]
    row = dict(agents.entry(agents.BUILTINS["codex"]), path=sys.executable, status="detected")
    monkeypatch.setattr(agents, "detect", lambda *args: [row])
    monkeypatch.setattr(agents, "locate", lambda _: sys.executable)
    service.discover()
    service.put("connected", {"codex": True})
    yield service, path, events
    service.db.close()


def test_session_constrained_to_authorized_project_and_own_runs(project):
    service, path, events = project
    bridge = Session(service, path, "codex")
    assert bridge.call("list-agents", {})["agents"] == [dict(id="codex", name="Codex")]
    command = {"agent": "codex", "task": "@all inspect the tree"}
    for params in (command | {"agent": "all"}, command | {"agent": "claude"},
                   command | {"confirmInPlace": True}, command | {"project": path},
                   command | {"task": "API_KEY=redact"}):
        with pytest.raises(ValueError):
            bridge.call("run-task", params)
    with pytest.raises(ValueError):
        bridge.call("report.action", {"action": "merge"})
    assert not service.list_runs()
    run = bridge.call("run-task", command)
    assert run["status"] == "running"
    assert bridge.call("run-task", command)["status"] == "queued"
    starts = [value for name, value in events if name == "pty.start"]
    assert len(starts) == 1 and starts[0]["cwd"] != path
    assert starts[0]["argv"][-1] == command["task"]
    key = {"id": run["id"]}
    with pytest.raises(ValueError):
        Session(service, path, "codex").call("get-report", key)
    Path(starts[0]["log"]).write_text("token=hidden")
    service.call("pty.exit", {**key, "code": 0})
    report = bridge.call("get-report", key)
    assert report["status"] == "succeeded"
    assert report["summary"] == "[withheld]"
    assert path not in json.dumps(report)
    service.put("agents", {"codex": {"template": "custom {prompt}"}})
    assert bridge.call("list-agents", {})["agents"] == []
    service.put("settings", {"project": ""})
    with pytest.raises(ValueError):
        bridge.call("get-report", key)


@pytest.mark.parametrize("allow", ["", "all", "codex,unknown", "custom", "jules", "mcp"])
def test_rejects_unapproved_kinds(project, allow):
    service, path, _ = project
    with pytest.raises(ValueError):
        Session(service, path, allow)


def send(method, params=None, request_id=1):
    msg = {"jsonrpc": "2.0", "method": method, "params": params or {}}
    if request_id is not None:
        msg["id"] = request_id
    return json.dumps(msg).encode() + b"\n"


def test_stdio_requires_protocol_and_ignores_notifications(monkeypatch):
    calls = []
    monkeypatch.setattr(stdio, "request", lambda *args: calls.append(args) or {"result": {"agents": []}})
    payload = {"name": "list-agents"}
    modern = {"_meta": {"io.modelcontextprotocol/protocolVersion": "2026-07-28"}}
    packets = [
        b"bad\n", send("tools/call", payload), send("initialize", {"protocolVersion": "2025-11-25"}),
        send("notifications/initialized", request_id=None), send("tools/list"),
        send("tools/call", payload, request_id=None), send("tools/call", {"name": "report.action"}),
        send("tools/call", payload), send("server/discover", modern), send("tools/call", payload | modern),
    ]
    sink = BytesIO()
    stdio.serve("", BytesIO(b"".join(packets)), sink)
    replies = list(map(json.loads, sink.getvalue().splitlines()))
    assert len(replies) == 8
    assert replies[0]["error"]["code"] == -32700
    assert "error" in replies[1]
    assert replies[2]["result"]["protocolVersion"] == "2025-11-25"
    assert len(replies[3]["result"]["tools"]) == 3
    assert "error" in replies[4]
    assert replies[5]["result"]["isError"] is False
    assert replies[6]["result"]["supportedVersions"][0] == "2026-07-28"
    assert replies[7]["result"]["resultType"] == "complete"
    assert calls == [("", "list-agents", {})] * 2


@pytest.mark.skipif(os.name != "nt", reason="Windows named pipes")
def test_windows_stdio_named_pipe_and_desktop_handshake(project):
    from multiprocessing import AuthenticationError
    from multiprocessing.connection import Client
    from engine.mcp_server import connection

    service, path, _ = project
    service.db.close()
    secret = secrets.token_hex(32)
    env = os.environ | dict(ORCHESTRATOR_MCP_TOKEN=secret,
                            ORCHESTRATOR_MCP_PROJECT=path, ORCHESTRATOR_MCP_AGENTS="codex")
    with subprocess.Popen([sys.executable, "-m", "engine.main", str(service.home)],
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE, env=env) as desktop:
        deadline = Timer(45, desktop.kill)
        deadline.start()
        try:
            desktop.stdin.write(send("hello", request_id=0) + send("prepare"))
            desktop.stdin.flush()
            assert json.loads(desktop.stdout.readline())["result"]["protocol"] == 1
            assert json.loads(desktop.stdout.readline())["result"] is True
            assert json.loads(desktop.stdout.readline())["method"] == "mcp.ready"
            with pytest.raises(AuthenticationError):
                Client(**(connection(secret) | {"authkey": secrets.token_bytes(32)}))
            replies = subprocess.check_output(
                [sys.executable, "-I", "scripts/mcp_server.py"],
                input=(send("initialize") + send("notifications/initialized", request_id=None)
                       + send("tools/call", {"name": "list-agents"})
                       + send("tools/call", {"name": "run-task", "arguments": {"agent": "all", "task": "x"}})),
                env=env, timeout=15,
            )
            assert secret.encode() not in replies
            _, listed, denied = map(json.loads, replies.splitlines())
            assert listed["result"]["isError"] is False
            assert denied["result"]["isError"] is True
        finally:
            desktop.stdin.close()
            deadline.cancel()
            desktop.wait(timeout=10)
