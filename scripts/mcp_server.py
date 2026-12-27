"""MCP stdio front end for an explicitly enabled local Orchestrator desktop."""
import json
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from engine.mcp_server import LIMIT, request
from engine.protocols import CLIENT, MCP_VERSIONS, MODERN


def tool(name, description, *args):
    return dict(name=name, description=description, inputSchema={
        "type": "object", "properties": {arg: {"type": "string"} for arg in args},
        "additionalProperties": False, "required": list(args),
    })


TOOLS = [
    tool("list-agents", "List approved connected CLIs in the selected Git project."),
    tool("run-task", "Queue one isolated coding task. May consume provider credits. Returns a run ID.",
         "agent", "task"),
    tool("get-report", "Fetch status and any finished report for a run submitted in this session.", "id"),
]
INFO = {"serverInfo": CLIENT, "capabilities": {"tools": {}}}


def serve(token, source, sink):
    ready = initialized = False
    while raw := source.readline(LIMIT + 1):
        if len(raw) > LIMIT:
            return
        packet = {"jsonrpc": "2.0", "id": None}
        try:
            msg = json.loads(raw.decode("utf-8"))
            if (not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0"
                    or not isinstance(msg.get("method"), str)):
                raise ValueError
            method, params = msg["method"], msg.get("params", {})
            if "id" not in msg:
                if method == "notifications/initialized" and initialized:
                    ready = True
                continue
            if type(msg["id"]) not in (str, int) or not isinstance(params, dict):
                raise ValueError
            packet["id"] = msg["id"]
            version = params.get("_meta", {}).get("io.modelcontextprotocol/protocolVersion")
            if method == "initialize":
                requested = params.get("protocolVersion")
                selected = requested if requested in MCP_VERSIONS else MCP_VERSIONS[0]
                packet["result"] = dict(INFO, protocolVersion=selected)
                initialized, ready = True, False
            elif method == "ping":
                packet["result"] = {}
            elif version and version != MODERN:
                packet["error"] = dict(code=-32022, message="Unsupported protocol version",
                                       data=dict(requested=version, supported=[MODERN, *MCP_VERSIONS]))
            elif method == "server/discover" and version == MODERN:
                packet["result"] = dict(INFO, supportedVersions=[MODERN, *MCP_VERSIONS])
            elif not ready and version != MODERN:
                packet["error"] = dict(code=-32600, message="Initialize the MCP session first")
            elif method == "tools/list":
                packet["result"] = {"tools": TOOLS}
            elif method == "tools/call":
                if params.get("name") not in [t["name"] for t in TOOLS]:
                    packet["error"] = dict(code=-32602, message="Unknown tool")
                else:
                    try:
                        response = request(token, params["name"], params.get("arguments", {}))
                    except Exception:
                        response = {"error": "Desktop unavailable. Check Orchestrator before retrying a task."}
                    text = response.get("error") or json.dumps(response["result"], ensure_ascii=False)
                    packet["result"] = dict(isError="error" in response, content=[dict(type="text", text=text)])
            else:
                packet["error"] = dict(code=-32601, message="Method unavailable")
            if version == MODERN and "result" in packet:
                packet["result"]["resultType"] = "complete"
        except (json.JSONDecodeError, UnicodeError, RecursionError):
            packet["error"] = dict(code=-32700, message="Malformed message")
        except (ValueError, TypeError, KeyError, AttributeError):
            packet["error"] = dict(code=-32600, message="Invalid request")
        sink.write(json.dumps(packet, allow_nan=False).encode() + b"\n")
        sink.flush()


if __name__ == "__main__":
    serve(os.environ.pop("ORCHESTRATOR_MCP_TOKEN", ""), sys.stdin.buffer, sys.stdout.buffer)
