"""Newline-delimited JSON-RPC entrypoint. Only protocol data goes to stdout."""
import json
import os
import sys
import threading
from concurrent.futures import Future
from queue import Queue
from pathlib import Path

from engine.service import Service
from engine.config import scrub

output_lock = threading.Lock()


def send(**message):
    data = json.dumps({"jsonrpc": "2.0", **message}, allow_nan=False, separators=(",", ":"))
    with output_lock:
        print(data, flush=True)


def validate(request):
    if not isinstance(request, dict) or request.get("jsonrpc") != "2.0":
        raise ValueError("Expected JSON-RPC 2.0")
    if not isinstance(request.get("method"), str) or not isinstance(request.get("params", {}), dict):
        raise ValueError("Method and parameters required")
    if "id" in request and type(request["id"]) is not int:
        raise ValueError("Invalid request id")
    return request


def problem(exc, where):
    # No raw requests, tracebacks, prompts, paths or credential values in diagnostics.
    try:
        frame = exc.__traceback__
        while frame and frame.tb_next:
            frame = frame.tb_next
        origin = f"{frame.tb_frame.f_code.co_name}:{frame.tb_lineno}" if frame else "unknown"
        print(f"{where}: {type(exc).__name__} in {origin}", file=sys.stderr, flush=True)
    except Exception:
        pass


def failure(request_id, exc):
    problem(exc, "request")
    try:
        text = scrub(str(exc)) if isinstance(exc, (ValueError, TimeoutError, RuntimeError)) else type(exc).__name__
        if text == "[withheld]":
            text = "Request failed. Sensitive details were withheld."
        send(id=request_id, error={"code": -32000, "message": text[:700]})
    except Exception as err:
        problem(err, "error reply")


def posted(callback):
    try:
        callback()
    except Exception as exc:
        problem(exc, "posted callback")


def reply(request_id, future):
    try:
        send(id=request_id, result=scrub(future.result()))
    except Exception as exc:
        failure(request_id, exc)


def main():
    # Never pass the optional desktop bridge secret to agents, Git or probes.
    mcp = tuple(os.environ.pop("ORCHESTRATOR_MCP_" + field, "")
                for field in ("TOKEN", "PROJECT", "AGENTS"))
    if sys.platform == "win32" and getattr(sys, "frozen", False):
        # Restore the system DLL search path for Git and version probes.
        # See PyInstaller's "Launching External Programs" guidance.
        import ctypes
        ctypes.windll.kernel32.SetDllDirectoryW(None)
    inbox = Queue(maxsize=128)
    service = Service(Path(sys.argv[1]), lambda method, params: send(method=method, params=params), inbox.put)

    service.fast_discovery = True

    def read():
        for line in sys.stdin.buffer:
            inbox.put(line)
        inbox.put(None)

    threading.Thread(target=read, daemon=True, name="stdio").start()
    booted = False
    reap = None
    while (line := inbox.get()) is not None:
        request = None
        try:
            if callable(line):
                posted(line)
                continue
            request = validate(json.loads(line))
            result = service.call(request["method"], request.get("params", {}))
            if isinstance(result, Future):
                result.add_done_callback(lambda f, i=request["id"]: reply(i, f))
            elif "id" in request:
                send(id=request["id"], result=scrub(result))
                booted |= request["method"] not in ("hello", "prepare")
                if request["method"] == "prepare" and mcp and all(mcp):
                    # Rust consumes the hello reply before it can receive events.
                    from engine import mcp_server
                    mcp_server.start(service, inbox.put, *mcp)
                    mcp = None
        except Exception as exc:
            if request is None or "id" in request:
                failure(request and request["id"], exc)
            else:
                problem(exc, "notification")
        finally:
            if booted:
                try:
                    allowed = not (service.requests or service.planning or service.list_runs(active=True)
                                   or getattr(service, "voice_active", False) or getattr(service, "connect_busy", False)
                                   or service.pending_chat)
                    if allowed != reap:
                        send(method="worker.reap", params={"allowed": allowed})
                        reap = allowed
                except Exception as exc:
                    problem(exc, "reap state")
    service.local.close()
    if getattr(service, "speech", None):
        service.speech.close()


if __name__ == "__main__":
    main()
