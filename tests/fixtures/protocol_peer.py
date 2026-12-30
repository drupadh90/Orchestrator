"""Offline JSON-RPC fixture. Invoked by test_protocol_clients.py, never shipped."""
import json
from pathlib import Path
import subprocess
import sys
import time


def recv(method=None):
    line = sys.stdin.buffer.readline()
    if not line:
        sys.exit(0)
    item = json.loads(line)
    assert item["jsonrpc"] == "2.0"
    if method:
        assert method == item["method"], (method, item)
    return item


def send(**message):
    print(json.dumps({"jsonrpc": "2.0", **message}), flush=True)


def reply(request, **result):
    send(id=request["id"], result=result)


def notice(name, **changes):
    send(method="session/update", params={"sessionId": "one", "update": {"sessionUpdate": name, **changes}})


def block(kind, task):
    child = subprocess.Popen([sys.executable, "-c", "import time;time.sleep(30)"])
    Path("pid").write_text(str(child.pid))
    if kind == "acp":
        notice("agent_message_chunk", content={"type": "text", "text": "working"})
        data = recv("session/cancel")
        assert data["params"]["sessionId"] == "one"
    else:
        send(method="notifications/progress", params={"progressToken": "run", "progress": 1})
        data = recv("notifications/cancelled")
        assert data["params"]["requestId"] == task["id"]
    assert "id" not in data
    Path("cancelled").touch()
    time.sleep(30)  # Force job/process-group cleanup, even for an uncooperative peer.


mode = sys.argv[1]
if mode == "modern":
    hello = recv("server/discover")
else:
    hello = recv("initialize")
if mode == "hang":
    time.sleep(30)
elif mode == "oversized":
    print("X" * (1024 * 1024 + 1), flush=True)
elif mode == "broken":
    print("not a protocol response", flush=True)
elif mode == "wrong-id":
    send(id=99, result={})
elif mode == "error":
    send(id=hello["id"], error={"code": -32000, "message": "sign in first"})
elif mode == "permission" or mode.startswith("acp"):
    assert hello["params"]["protocolVersion"] == 1
    assert hello["params"]["clientCapabilities"] == {}
    reply(hello, protocolVersion=1, agentCapabilities={})
    session = recv("session/new")
    assert Path(session["params"]["cwd"]).samefile(Path.cwd())
    assert session["params"]["mcpServers"] == []
    reply(session, sessionId="one")
    task = recv("session/prompt")
    assert task["params"]["sessionId"] == "one"
    prompt = task["params"]["prompt"][0]["text"]
    if mode == "permission":
        send(id="permission", method="session/request_permission",
             params={"sessionId": "one", "options": [{"optionId": "ok", "kind": "allow_once"}]})
        response = recv()
        assert response["id"] == "permission"
        assert response["result"]["outcome"] == {"outcome": "cancelled"}
        Path("denied").touch()
        notice("agent_message_chunk", content={"type": "text", "text": "Continuing without permission"})
        reply(task, stopReason="end_turn")
    elif mode == "acp-stop":
        block("acp", task)
    else:
        notice("tool_call", title="Read sample")
        notice("agent_thought_chunk", content={"type": "text", "text": "private"})
        notice("agent_message_chunk", content={"type": "text", "text": "answer: "})
        notice("agent_message_chunk", content={"type": "text", "text": prompt})
        reply(task, stopReason="refusal" if mode == "acp-refusal" else "end_turn")
else:
    if mode == "modern":
        assert hello["params"]["_meta"]["io.modelcontextprotocol/protocolVersion"] == "2026-07-28"
        reply(hello, resultType="complete", supportedVersions=["2026-07-28"], capabilities={"tools": {}})
    else:
        assert hello["params"]["protocolVersion"] == "2025-11-25"
        reply(hello, protocolVersion="2025-03-26", capabilities={"tools": {}})
        assert "id" not in recv("notifications/initialized")
    tools = recv("tools/list")
    if mode == "modern":
        assert "io.modelcontextprotocol/clientCapabilities" in tools["params"]["_meta"]
    if mode in ("paged", "ambiguous"):
        reply(tools, tools=[{"name": "first", "inputSchema": {"type": "object"}}], nextCursor="next")
        tools = recv("tools/list")
        assert tools["params"]["cursor"] == "next"
    reply(tools, tools=[{"name": "second", "inputSchema": {"type": "object"}}])
    task = recv("tools/call")
    Path("called").touch()
    assert task["params"]["name"] == "second"
    args = task["params"]["arguments"]
    send(id="ping", method="ping")
    assert recv() == {"jsonrpc": "2.0", "id": "ping", "result": {}}
    if mode == "mcp-stop":
        block("mcp", task)
    elif mode == "elicitation":
        send(id=8, method="elicitation/create", params={"message": "approve"})
        assert recv()["error"]["code"] == -32601
        Path("denied").touch()
    elif mode == "paged":
        reply(task, structuredContent=args, content=[])
    elif mode == "tool-error":
        reply(task, content=[{"type": "text", "text": "task failed"}], isError=True)
    else:
        token = task["params"]["_meta"]["progressToken"]
        send(method="notifications/progress", params={"progressToken": token, "progress": 1, "message": "working"})
        reply(task, resultType="complete", content=[{"type": "text", "text": args["prompt"]}])
