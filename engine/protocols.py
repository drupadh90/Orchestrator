"""One-turn ACP and MCP clients. No shell, automatic permission grants or network listener."""
import io
import json
import os
from pathlib import Path
import queue
import re
import signal
import subprocess
import threading
import time

LIMIT = 1024 * 1024
from engine import __version__

CLIENT = {"name": "orchestrator", "version": __version__}
MCP_VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
MODERN = "2026-07-28"


def _windows_job(process):
    """Assign a non-inheritable kill-on-close job before sending the first request."""
    import ctypes as c
    from ctypes.wintypes import DWORD, HANDLE

    class Basic(c.Structure):
        _fields_ = [
            ("time", c.c_int64 * 2), ("flags", DWORD),
            ("working_set", c.c_size_t * 2), ("limit", DWORD),
            ("affinity", c.c_size_t), ("priority", DWORD), ("scheduling", DWORD),
        ]

    class Extended(c.Structure):
        _fields_ = [("basic", Basic), ("io", c.c_uint64 * 6), ("memory", c.c_size_t * 4)]

    kernel = c.WinDLL("kernel32", use_last_error=True)
    kernel.CreateJobObjectW.restype = HANDLE
    kernel.CloseHandle.argtypes = [HANDLE]
    kernel.SetInformationJobObject.argtypes = [HANDLE, c.c_int, c.c_void_p, DWORD]
    kernel.AssignProcessToJobObject.argtypes = [HANDLE, HANDLE]
    job = kernel.CreateJobObjectW(None, None)
    if not job:
        raise c.WinError(c.get_last_error())
    info = Extended()
    info.basic.flags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    if (not kernel.SetInformationJobObject(job, 9, c.byref(info), c.sizeof(info))
            or not kernel.AssignProcessToJobObject(job, int(process._handle))):
        error = c.get_last_error()
        kernel.CloseHandle(job)
        raise c.WinError(error)
    return lambda: kernel.CloseHandle(job)


def _write_pipe(stream, outgoing):
    # Writes may block indefinitely if the other process stops reading. The
    # request deadline and cancellation must remain live even in that case.
    try:
        with stream:
            while (packet := outgoing.get()) is not None:
                stream.write(packet)
                stream.flush()
    except OSError:
        pass


def _read_pipe(stream, incoming, closed):
    try:
        with stream:
            while not closed.is_set():
                packet = stream.readline(LIMIT + 1)
                if not packet:
                    break
                incoming.put(packet)
                if len(packet) > LIMIT:
                    break
    except OSError:
        pass
    finally:
        if not closed.is_set():
            incoming.put(None)


def _stderr(stream, tail):
    try:
        with stream:
            while data := stream.read1(4096):
                tail.extend(data)
                del tail[:-4096]
    except OSError:
        pass


class _Stdio:
    def __init__(self, argv, cwd, cancel, emit, timeout, env):
        self.cancel = cancel
        self.emit = emit
        self.deadline = time.monotonic() + timeout
        self.incoming = queue.Queue(4)
        self.outgoing = queue.Queue(4)
        self.closed = threading.Event()
        self.tail = bytearray()
        self.session = None
        self.text = io.StringIO()
        self.serial = 0
        self.hook = getattr(cancel, "on_cancel", None)
        self.proc = subprocess.Popen(
            argv, cwd=cwd, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, start_new_session=os.name != "nt",
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        self.close_job = None
        self.threads = []
        try:
            if os.name == "nt":
                self.close_job = _windows_job(self.proc)
            for target, args in (
                (_write_pipe, (self.proc.stdin, self.outgoing)),
                (_read_pipe, (self.proc.stdout, self.incoming, self.closed)),
                (_stderr, (self.proc.stderr, self.tail)),
            ):
                thread = threading.Thread(target=target, args=args, daemon=True)
                thread.start()
                self.threads.append(thread)
            if self.hook:
                self.hook(self._wake)
        except BaseException:
            self.close()
            raise

    def _wake(self):
        try:
            self.incoming.put_nowait(None)
        except queue.Full:
            pass  # Already awake. Every received packet checks the cancellation flag.

    def close(self):
        self.closed.set()
        try:
            self.outgoing.put_nowait(None)
        except queue.Full:
            pass
        # Closing stdin gives the peer a short chance to process cancellation
        # and leave cleanly. Force cleanup of descendants even if the peer exited.
        try:
            self.proc.wait(timeout=0.25)
        except subprocess.TimeoutExpired:
            pass
        if self.close_job:
            self.close_job()
        elif os.name == "nt":
            self.proc.kill()
        else:
            try:
                os.killpg(self.proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        self.proc.wait(timeout=5)
        for pending in (self.incoming, self.outgoing):
            while not pending.empty():
                try:
                    pending.get_nowait()
                except queue.Empty:
                    break
        self.outgoing.put_nowait(None)
        for thread in self.threads:
            thread.join(timeout=0.25)
        for stream, thread in zip((self.proc.stdin, self.proc.stdout, self.proc.stderr), self.threads):
            if not thread.is_alive():
                stream.close()

    def send(self, **fields):
        packet = json.dumps({"jsonrpc": "2.0", **fields}, ensure_ascii=False,
                            allow_nan=False, separators=(",", ":")).encode("utf-8") + b"\n"
        if len(packet) > LIMIT:
            raise ValueError("Protocol request exceeds 1 MiB")
        try:
            self.outgoing.put_nowait(packet)
        except queue.Full:
            raise ValueError("Protocol peer stopped reading requests") from None

    def receive(self, method):
        while not self.cancel.is_set() and (remaining := self.deadline - time.monotonic()) > 0:
            try:
                # The queue's cancellation hook wakes us immediately. A plain
                # threading.Event from a standalone caller has no such hook.
                raw = self.incoming.get(timeout=remaining if self.hook else min(remaining, 0.1))
            except queue.Empty:
                continue
            if self.cancel.is_set():
                break
            if raw is None:
                detail = self.tail.decode("utf-8", "replace").strip()
                from engine.config import SENSITIVE
                if SENSITIVE.search(detail):
                    detail = "[diagnostic omitted because it may contain credentials]"
                raise ValueError(f"Protocol peer exited during {method}. {detail}".strip())
            if len(raw) > LIMIT:
                raise ValueError("Protocol response exceeds 1 MiB")
            try:
                msg = json.loads(raw.decode("utf-8"))
            except (ValueError, RecursionError):
                raise ValueError("Invalid JSON on protocol stdout") from None
            if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0":
                raise ValueError("Expected a JSON-RPC 2.0 message")
            return msg
        reason = "Cancelled" if self.cancel.is_set() else "Protocol timeout"
        if method == "session/prompt":
            self.send(method="session/cancel", params={"sessionId": self.session})
        elif method.startswith("tools/"):
            self.send(method="notifications/cancelled",
                      params={"requestId": self.serial, "reason": reason})
        raise ValueError(reason)

    def _request(self, method, request_id):
        if method == "ping":
            self.send(id=request_id, result={})
            return
        if method == "session/request_permission":
            self.send(id=request_id, result={"outcome": {"outcome": "cancelled"}})
            return
        else:
            self.send(id=request_id, error={"code": -32601, "message": "Client method unavailable"})
        raise ValueError(f"Client request denied. This run cannot approve {method[:120]}")

    def _notification(self, method, params, active):
        if method == "notifications/progress" and active == "tools/call":
            if params.get("progressToken") == "run":
                value = params.get("message") or str(params.get("progress", ""))
                if isinstance(value, str) and value:
                    self.emit(value[:4096] + "\n")
        elif method == "session/update" and active == "session/prompt":
            update = params.get("update")
            if params.get("sessionId") != self.session or not isinstance(update, dict):
                return
            kind = update.get("sessionUpdate")
            if kind == "agent_message_chunk":
                block = update.get("content")
                if isinstance(block, dict) and block.get("type") == "text":
                    part = block.get("text")
                    if not isinstance(part, str) or self.text.tell() + len(part) > LIMIT:
                        raise ValueError("Invalid or oversized ACP message")
                    self.text.write(part)
                    self.emit(part)
            elif kind in ("tool_call", "tool_call_update"):
                label = update.get("title") or update.get("status")
                if isinstance(label, str):
                    self.emit(label[:4096] + "\n")

    def __call__(self, method, params, notify=False):
        if self.cancel.is_set():
            raise ValueError("Cancelled")
        if notify:
            self.send(method=method, params=params)
            return
        self.serial += 1
        self.send(id=self.serial, method=method, params=params)
        while True:
            msg = self.receive(method)
            if "method" in msg:
                name = msg["method"]
                data = msg.get("params", {})
                if not isinstance(name, str) or not isinstance(data, dict):
                    raise ValueError("Malformed protocol request")
                if "id" in msg:
                    self._request(name, msg["id"])
                else:
                    self._notification(name, data, method)
                continue
            if type(msg.get("id")) is not int or msg["id"] != self.serial:
                raise ValueError("Unexpected protocol response id")
            if "error" in msg:
                error = msg["error"]
                detail = error.get("message") if isinstance(error, dict) else "Invalid error"
                raise ValueError(f"{method} failed: {str(detail)[:4096]}")
            if not isinstance(msg.get("result"), dict):
                raise ValueError(f"Invalid result for {method}")
            return msg["result"]


def _arguments(data, prompt, cwd):
    """Expand values once. Neither task text nor replacements become JSON syntax."""
    remaining = LIMIT
    def substitute(match):
        nonlocal remaining
        value = prompt if match[0] == "{prompt}" else cwd
        remaining -= len(value)
        if remaining < 0:
            raise ValueError("MCP arguments exceed 1 MiB")
        return value

    def walk(value):
        if isinstance(value, str):
            return re.sub(r"\{(?:prompt|cwd)\}", substitute, value)
        if isinstance(value, list):
            return [walk(item) for item in value]
        if isinstance(value, dict):
            return {key: walk(item) for key, item in value.items()}
        return value

    if not isinstance(data, dict):
        raise ValueError("MCP arguments must be an object")
    return walk(data)


def call_mcp(rpc, prompt, cwd, options, emit):
    """Shared MCP lifecycle for stdio and the HTTP transport."""
    version = options.get("protocolVersion", MCP_VERSIONS[0])
    metadata = {}
    if version == MODERN:
        metadata = {
            "io.modelcontextprotocol/protocolVersion": MODERN,
            "io.modelcontextprotocol/clientInfo": CLIENT,
            "io.modelcontextprotocol/clientCapabilities": {},
        }
        info = rpc("server/discover", {"_meta": metadata})
        if MODERN not in info.get("supportedVersions", []):
            raise ValueError("MCP server does not support the configured version")
    elif version in MCP_VERSIONS:
        info = rpc("initialize", {"protocolVersion": version, "clientInfo": CLIENT, "capabilities": {}})
        if info.get("protocolVersion") not in MCP_VERSIONS:
            raise ValueError("Incompatible MCP version")
        rpc("notifications/initialized", {}, notify=True)
    else:
        raise ValueError("Unknown MCP protocol version")
    caps = info.get("capabilities")
    if not isinstance(caps, dict) or not isinstance(caps.get("tools"), dict):
        raise ValueError("MCP server does not advertise tools")
    params = {"_meta": metadata} if metadata else {}
    selected = options.get("tool")
    names = set()
    for _ in range(32):
        page = rpc("tools/list", params)
        if not isinstance(page.get("tools"), list):
            raise ValueError("Invalid MCP tools list")
        for tool in page["tools"]:
            name = tool.get("name") if isinstance(tool, dict) else None
            if not isinstance(name, str) or not name or len(name) > 256 or len(names) >= 4096:
                raise ValueError("Invalid or oversized MCP tools list")
            names.add(name)
        cursor = page.get("nextCursor")
        if selected in names or cursor is None:
            break
        if not isinstance(cursor, str) or not cursor:
            raise ValueError("Invalid MCP tools cursor")
        params = {**params, "cursor": cursor}
    else:
        raise ValueError("MCP server returned too many tool pages")
    if not selected and len(names) == 1:
        selected = next(iter(names))
    if selected not in names:
        raise ValueError("Set tool to an available MCP tool. Choices: " + ", ".join(sorted(names)[:12]))
    if options.get("discoverOnly"):
        # Tools can have side effects and need not accept an "OK" prompt.
        return "OK"
    args = _arguments(options.get("arguments", {"prompt": "{prompt}"}), prompt, cwd)
    result = rpc("tools/call", {"name": selected, "arguments": args,
                                "_meta": {**metadata, "progressToken": "run"}})
    blocks = result.get("content", [])
    if not isinstance(blocks, list):
        raise ValueError("Invalid MCP tool content")
    answer = "\n".join(b["text"] for b in blocks if isinstance(b, dict)
                       and b.get("type") == "text" and isinstance(b.get("text"), str))
    if not answer and isinstance(result.get("structuredContent"), dict):
        answer = json.dumps(result["structuredContent"], ensure_ascii=False)
    if result.get("isError"):
        raise ValueError(answer[:4096] or "MCP tool failed")
    if result.get("resultType", "complete") != "complete" or not answer.strip():
        raise ValueError("MCP tool returned no complete text or structured result")
    emit(answer)
    return answer


def _acp(rpc, prompt, cwd):
    hello = rpc("initialize", {"protocolVersion": 1, "clientCapabilities": {}, "clientInfo": CLIENT})
    if type(hello.get("protocolVersion")) is not int or hello["protocolVersion"] != 1:
        raise ValueError("Expected ACP version 1")
    rpc.session = rpc("session/new", {"cwd": cwd, "mcpServers": []}).get("sessionId")
    if not isinstance(rpc.session, str) or not rpc.session:
        raise ValueError("Missing ACP session id")
    result = rpc("session/prompt", {"sessionId": rpc.session, "prompt": [{"type": "text", "text": prompt}]})
    if result.get("stopReason") != "end_turn":
        raise ValueError(f"ACP agent stopped: {str(result.get('stopReason'))[:200]}")
    text = rpc.text.getvalue()
    if not text.strip():
        raise ValueError("ACP agent returned no assistant text")
    return text


def execute(kind, argv, cwd, prompt, options, cancel, emit):
    """Launch one approved local stdio command and return its final report text."""
    if kind not in ("mcp", "acp") or not argv or not Path(argv[0]).is_absolute():
        raise ValueError("A resolved MCP or ACP executable is required")
    if os.name == "nt" and Path(argv[0]).suffix.lower() != ".exe":
        raise ValueError("Protocol clients require a direct Windows executable")
    if cancel.is_set():
        raise ValueError("Cancelled")
    cwd = str(Path(cwd).resolve(strict=True))
    timeout = options.get("timeout", 600)
    if type(timeout) not in (int, float) or not 0 < timeout <= 3600:
        raise ValueError("Invalid protocol timeout")
    try:
        from engine.agents import cli_environment
        env = cli_environment(options.get("env"), options.get("id", ""))
        rpc = _Stdio(argv, cwd, cancel, emit, timeout, env)
        try:
            if kind == "mcp":
                return call_mcp(rpc, prompt, cwd, options, emit)
            return _acp(rpc, prompt, cwd)
        finally:
            rpc.close()
    except (OSError, subprocess.SubprocessError, RecursionError) as exc:
        raise ValueError(f"Failed to run {kind.upper()} process: {exc}") from exc
