"""Bounded direct HTTP transports. No cookies, redirects, ambient authentication or proxy forwarding."""
import hashlib
import io
import json
import re
import socket
import threading
import time
from contextlib import closing, suppress
from http import client
from urllib.parse import urlsplit

LOCAL = {"compatible-local", "webhook-local", "mcp-local"}
CLOUD = {"copilot-cloud": "https://api.github.com", "jules": "https://jules.googleapis.com"}
CUSTOM = LOCAL | {"compatible", "webhook", "mcp-http", "suparagent", "grok-bot", "chatgpt-dots"}
PROVIDERS = CUSTOM | set(CLOUD) | {"deepseek"}
LIMIT = 1024 * 1024


def endpoint(value, local=False):
    u = urlsplit(value)
    if (not value.isascii() or not u.hostname or u.username is not None or u.password is not None
            or any(c in value for c in "\\?#%") or any(ord(c) <= 32 or ord(c) == 127 for c in value)
            or u.scheme not in ("https", "http") or u.port == 0 or ".." in u.path.split("/")
            or ((local or u.scheme == "http") and u.hostname not in ("127.0.0.1", "::1", "localhost"))):
        raise ValueError("Use a credential-free HTTPS endpoint or an HTTP loopback address")
    return u


def parts(provider, model):
    if provider in ("grok-bot", "chatgpt-dots"):
        # A routine URL identifies the destination. The bearer belongs only in the vault.
        u = endpoint(model)
        if provider == "chatgpt-dots" and (u.scheme != "https" or not u.path.endswith("/ask") or "|" in model):
            raise ValueError("Enter the HTTPS /ask URL of your ChatGPT Dots bridge")
        if u.scheme != "https" or not u.path.strip("/") or "|" in model:
            raise ValueError("Enter the complete HTTPS webhook URL from your Grok Bot routine")
        return model, ""
    if provider in CLOUD:
        from engine.cloud import target
        target(model)
        return CLOUD[provider], model
    if provider == "deepseek":
        base, name = "https://api.deepseek.com", model
    else:
        base, _, name = model.partition("|")
        base, name = base.strip(), name.strip()
        endpoint(base, provider in LOCAL)
    if provider.startswith("compatible") or provider == "deepseek":
        if not name or len(name) > 256 or name.startswith("-"):
            raise ValueError("Enter a base URL followed by | and the model ID")
    if provider.startswith("mcp-") and not name:
        raise ValueError("Enter the MCP endpoint followed by | and the tool name")
    return base.rstrip("/") if provider.startswith("compatible") else base, name


def enrich(row):
    provider = row["provider"]
    row = dict(row)
    row["capabilities"] = ["chat", "edit-files", "reports"] if row.get("fileProposal") else ["reports"] if provider in CLOUD or provider in ("suparagent", "grok-bot") else ["chat", "reports"]
    if provider in PROVIDERS:
        base, _ = parts(provider, row["model"])
        # New endpoint -> new vault account. Imported metadata can never redirect a saved key.
        bound = json.dumps([row["id"], provider, base]).encode()
        row["credentialId"] = "e-" + hashlib.sha256(bound).hexdigest()[:36]
    from engine.agents import BUILTINS
    aliases = list(row.get("aliases", []))
    for preset in BUILTINS.values():
        if (preset.get("provider") == provider and preset.get("preset")
                and (not preset.get("endpoint") or preset["endpoint"] == row["model"].partition("|")[0].strip().rstrip("/"))):
            aliases.extend([preset["id"], preset["name"], *preset["aliases"]])
    row["aliases"] = aliases + [provider]
    row["remoteAction"] = row.get("fileProposal", False) or provider in CLOUD or provider in (
        "suparagent", "grok-bot", "chatgpt-dots", "mcp-http", "mcp-local", "webhook", "webhook-local")
    return row


def manifest_record(item):
    prefix = {"http": "webhook", "api": "compatible", "mcp": "mcp-http"}[item["kind"]]
    if item["auth"] == "none":
        prefix = "mcp-local" if prefix == "mcp-http" else prefix + "-local"
    suffix = item.get("model") or item.get("tool", "")
    model = item["endpoint"] + (" | " + suffix if suffix else "")
    parts(prefix, model)
    return dict(id=item["id"], type="api", provider=prefix, model=model, aliases=item["aliases"],
                name=item["name"], status="configured", error=None, path=None, version=None,
                fileProposal="edit-files" in item["capabilities"],
                template="", url=item["installUrl"], manifest=True)


def read_stream(response, event):
    remaining = LIMIT
    data = []
    sse = response.getheader("Content-Type", "").startswith("text/event-stream")
    while True:
        line = response.readline(remaining + 1)
        remaining -= len(line)
        if remaining < 0:
            raise ValueError("Stream exceeds 1 MiB limit")
        if not line and not data:
            raise ValueError("Stream ended before the final result")
        raw = line.strip()
        if sse and raw:
            if raw.startswith(b"data:"):
                data.append(raw[5:].lstrip())
            continue
        if sse:
            raw = b"\n".join(data)
            data.clear()
        if raw:
            item = json.loads(raw)
            if event(item):
                return item


class BotReader(io.RawIOBase):
    """Poll Stop even on Windows, where shutdown can leave a recv blocked."""
    def __init__(self, sock, guard, timeout):
        self.sock, self.guard = sock, guard
        self.deadline = time.monotonic() + timeout
        # Keep the socket alive when http.client closes a nonpersistent connection.
        self.stream = sock.makefile("rb", buffering=0)
        sock.settimeout(0.25)

    def makefile(self, mode):
        return io.BufferedReader(self)

    def readable(self):
        return True

    def readinto(self, buf):
        while time.monotonic() < self.deadline:
            self.guard()
            try:
                return self.sock.recv_into(buf)
            except TimeoutError:
                # A timeout on socket.makefile() poisons the stream. Retry the
                # raw read only, never the outbound request.
                continue
        raise TimeoutError()

    def close(self):
        self.stream.close()
        super().close()


class Transport:
    def __init__(self, provider, base, key, cancel):
        self.origin = endpoint(base).netloc, urlsplit(base).scheme
        self.provider, self.key, self.cancel = provider, key, cancel
        self.headers = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream"}
        if key:
            if not re.fullmatch("[!-~]{1,1280}", key):
                raise ValueError("Invalid credential")
            if provider == "jules":
                self.headers["x-goog-api-key"] = key
            else:
                self.headers["Authorization"] = "Bearer " + key
        if provider == "copilot-cloud":
            self.headers.update({"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2026-03-10"})
        self.sock = None
        self.expired = False
        cancel.on_cancel(self.interrupt)

    def interrupt(self):
        sock = self.sock
        if sock:
            with suppress(OSError, AttributeError):
                sock.shutdown(socket.SHUT_RDWR)

    def expire(self):
        self.expired = True
        self.interrupt()

    def __call__(self, method, url, data=None, event=None):
        u = urlsplit(url)
        if (u.netloc, u.scheme) != self.origin or u.fragment or u.username or method not in ("GET", "POST"):
            raise ValueError("Refusing cross-origin request")
        stopping = self.provider == "suparagent" and method == "POST" and u.path.endswith("/stop")
        def guard():
            if (self.cancel.is_set() or self.expired) and not stopping:
                raise ValueError("Request stopped or timed out")
        guard()
        payload = json.dumps(data, allow_nan=False).encode() if data is not None else None
        if payload and len(payload) > LIMIT:
            raise ValueError("Request too large")
        connection = client.HTTPSConnection if u.scheme == "https" else client.HTTPConnection
        timeout = 170 if self.provider == "chatgpt-dots" else 60
        with closing(connection(u.hostname, u.port, timeout=5 if stopping else timeout)) as conn:
            conn.connect()
            # http.client clears conn.sock while reading a Connection: close response.
            self.sock = conn.sock
            guard()
            conn.request(method, (u.path or "/") + ("?" + u.query if u.query else ""),
                         body=payload, headers=self.headers.copy())
            if self.provider in ("chatgpt-dots", "grok-bot"):
                conn.response_class = lambda sock, **kw: client.HTTPResponse(
                    BotReader(sock, guard, timeout), **kw)
            with conn.getresponse() as response:
                if self.provider == "grok-bot":
                    # Only HTTP 200 is documented. A routine can filter a valid
                    # event. The webhook response is never the Bot's reply.
                    guard()
                    if response.status != 200:
                        raise ValueError(f"HTTP {response.status}. Check the Grok Bot routine, key and hourly limit.")
                    return {}
                if response.status not in (200, 201, 202, 204):
                    raise ValueError(f"HTTP {response.status}. Check endpoint, permissions and request format.")
                if self.provider.startswith("mcp-"):
                    session = response.getheader("Mcp-Session-Id")
                    if session and re.fullmatch("[!-~]{1,1024}", session):
                        self.headers["Mcp-Session-Id"] = session
                if response.status == 204 or response.status == 202 and self.provider.startswith("mcp-"):
                    return {}
                if event and response.getheader("Content-Type", "").split(";")[0] in (
                        "text/event-stream", "application/x-ndjson", "application/jsonl"):
                    result = read_stream(response, event)
                    guard()
                    return result
                raw = response.read(LIMIT + 1)
                guard()
                if len(raw) > LIMIT:
                    raise ValueError("Response too large")
                return json.loads(raw)


def mcp(request, base, prompt, cwd, options, emit):
    from engine.protocols import call_mcp
    counter = 0

    def rpc(method, params, notify=False):
        nonlocal counter
        counter += 1
        packet = dict(jsonrpc="2.0", method=method, params=params)
        if not notify:
            packet["id"] = counter

        def receive(body):
            if body.get("method") == "notifications/progress":
                emit(str(body.get("params", {}).get("message", "")))
            return body.get("id") == counter
        reply = request("POST", base, packet, event=receive)
        if notify:
            return None
        if reply.get("id") != counter or reply.get("jsonrpc") != "2.0" or "result" not in reply:
            raise ValueError("Remote MCP request failed")
        if method == "initialize":
            version = reply["result"]["protocolVersion"]
            if not re.fullmatch(r"\d{4}-\d\d-\d\d", version):
                raise ValueError("Invalid MCP version")
            request.headers["MCP-Protocol-Version"] = version
        return reply["result"]
    return call_mcp(rpc, prompt, cwd, options, emit)


def execute(agent, prompt, key, cancel, emit, run, options):
    provider = agent["provider"]
    base, name = parts(provider, agent["model"])
    request = Transport(provider, base, key, cancel)
    timer = threading.Timer(180, request.expire)
    timer.daemon = True
    timer.start()
    try:
        if provider == "chatgpt-dots":
            if not key:
                raise ValueError("Save the Dot bridge key in Windows Credential Manager")
            if run["test"]:
                check = request("POST", base, {"test": True})
                if check.get("subscribed") is not True:
                    raise ValueError("Subscribe your dot to question.created through the MCP plugin first")
                return "OK"
            reply = request("POST", base, {"task": prompt})
            answer = reply.get("answer")
            if not isinstance(answer, str) or not answer.strip():
                raise ValueError("No dot reply. Check the subscribed chat and permission to use the answer tool.")
            return answer
        if provider == "grok-bot":
            if not key:
                raise ValueError("Save the Grok Bot routine key in Windows Credential Manager")
            request("POST", base, {"task": prompt, "id": run["id"], "test": run["test"]})
            if run["test"]:
                return "Grok Bot accepted the test webhook. Check its chat for the outcome."
            return ("Grok Bot webhook received (HTTP 200). A routine filter may skip this event. "
                    "Open the Bot chat to check the result. Stop cannot recall this submission.")
        if provider in CLOUD:
            from engine.cloud import execute as submit
            return submit(provider, name, prompt, cancel, emit, request, test=run["test"])
        if provider == "suparagent":
            from engine.suparagent import execute as submit
            return submit(base, prompt, cancel, emit, request, test=run["test"])
        if provider.startswith("mcp-"):
            return mcp(request, base, prompt, run.get("cwd", ""), {**options, "tool": name, "discoverOnly": run["test"]}, emit)
        if provider.startswith("webhook"):
            def progress(item):
                if isinstance(item.get("delta"), str):
                    emit(item["delta"])
                return "result" in item or "error" in item
            reply = request("POST", base, {"task": prompt, "id": run["id"], "test": run["test"]}, event=progress)
            result = reply.get("result")
            if reply.get("error") or not isinstance(result, str) or not result.strip():
                raise ValueError("Webhook did not return a text result")
            return result
        from engine.providers import _text
        reply = request("POST", base + "/chat/completions",
                        {"model": name, "messages": [{"role": "user", "content": prompt}], "stream": False})
        return _text("openrouter", reply)
    except (OSError, client.HTTPException, KeyError, TypeError, AttributeError, json.JSONDecodeError, UnicodeError):
        raise ValueError("Remote request failed. Check connection and response format.") from None
    finally:
        timer.cancel()
