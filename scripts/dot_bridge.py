"""Optional single-owner WSGI bridge. Never imported by the desktop application.

Deploy separately behind an authenticated HTTPS reverse proxy. See docs/live-results.md.
The service only handles questions and matching text answers. No desktop control.
"""
import base64
from contextlib import closing
from datetime import datetime, timezone
import hashlib
import hmac
from http import client
import ipaddress
import json
import os
from pathlib import Path
import secrets
import socket
import tempfile
import threading
import time
from urllib.parse import urlsplit


def utc(seconds):
    return datetime.fromtimestamp(seconds, timezone.utc).isoformat().replace("+00:00", "Z")


def schema(*keys):
    return {"type": "object", "properties": {k: {"type": "string"} for k in keys},
            "required": list(keys), "additionalProperties": False}


EVENT = {"name": "question.created", "description": "A question submitted by the bridge owner.",
         "delivery": ["webhook"], "inputSchema": schema(),
         "payloadSchema": schema("question_id", "question")}
TOOL = {"name": "answer_question", "description": "Send one text answer to the owner of a pending question.",
        "inputSchema": schema("question_id", "answer"),
        "annotations": {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": True,
                        "openWorldHint": False}}


def valid_target(url):
    parts = urlsplit(url)
    if (not parts.hostname or parts.scheme != "https" or parts.username is not None
            or parts.port not in (None, 443) or not url.isascii() or len(url) > 4096
            or any(ord(c) < 33 or ord(c) > 126 or c in "#\\" for c in url)):
        raise ValueError("Expected a public HTTPS callback")
    return parts


def public_ip(host):
    # Resolve for every request. Dial the checked numeric address and retain
    # the original hostname for TLS and Host, with no proxy or redirects.
    addresses = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    if not addresses:
        raise ValueError("No public address")
    for _, _, _, _, addr in addresses:
        ip = ipaddress.ip_address(addr[0])
        if not ip.is_global or ip.is_multicast or ip.is_reserved or ip.is_loopback:
            raise ValueError("Callback must resolve exclusively to public IPs")
        if ip.version == 6 and (ip.ipv4_mapped or ip.sixtofour or ip.teredo
                                or ip not in ipaddress.ip_network("2000::/3")):
            raise ValueError("Unsupported IPv6 destination")
    return addresses[0][4][0]


def sign(secret, signed):
    if not isinstance(secret, str) or not secret.startswith("whsec_"):
        raise ValueError("Invalid signing key")
    key = base64.b64decode(secret[6:], validate=True)
    if not 24 <= len(key) <= 64:
        raise ValueError("Invalid key length")
    return "v1," + base64.b64encode(hmac.digest(key, signed, "sha256")).decode()


def deliver(sub, event):
    target = valid_target(sub["url"])
    ip = public_ip(target.hostname)
    raw = json.dumps(event, ensure_ascii=False, separators=(",", ":")).encode()
    if len(raw) > 256 * 1024:
        raise ValueError("Event too large")
    stamp = str(int(time.time()))
    eid = event.get("eventId") or secrets.token_hex(16)
    signed = (eid + "." + stamp + ".").encode() + raw
    signature = sign(sub["secret"], signed)
    if sub.get("rotateUntil", 0) > time.time():
        signature += " " + sign(sub["previous"], signed)
    headers = {"Content-Type": "application/json", "webhook-id": eid,
               "webhook-timestamp": stamp, "webhook-signature": signature,
               "X-MCP-Subscription-Id": sub["id"]}
    with closing(client.HTTPSConnection(target.hostname, 443, timeout=10)) as conn:
        # HTTPSConnection normally resolves its host via this socket factory.
        conn._create_connection = lambda address, timeout, source: socket.create_connection(
            (ip, 443), timeout, source)
        path = (target.path or "/") + (("?" + target.query) if target.query else "")
        conn.request("POST", path, raw, headers)
        with conn.getresponse() as reply:
            if not 200 <= reply.status < 300:
                raise ValueError("Webhook rejected")
            if event.get("type") == "verification":
                echoed = json.loads(reply.read(4097)).get("challenge")
                if not isinstance(echoed, str) or not hmac.compare_digest(echoed, event["challenge"]):
                    raise ValueError("Verification failed")


class Bridge:
    """Exactly one authenticated owner and one active subscription per deployment."""
    def __init__(self, state, app_key, proxy_key):
        if (app_key == proxy_key or any(len(k) < 32 or not k.isascii() or not k.isalnum()
                                       for k in (app_key, proxy_key))):
            raise ValueError("Use two different random 32-byte hex keys")
        self.auth = {"/ask": "Bearer " + app_key, "/mcp": "Bearer " + proxy_key}
        self.owner = hashlib.sha256(proxy_key.encode()).hexdigest()
        self.path = Path(state)
        self.lock = threading.Lock()
        self.questions = {}
        self.sub = json.loads(self.path.read_bytes()) if self.path.exists() else {}
        if self.sub.get("owner") != self.owner:
            self.sub = {}

    def persist(self, sub):
        with tempfile.NamedTemporaryFile(dir=self.path.parent, mode="w", delete=False) as f:
            json.dump(sub, f)
        os.replace(f.name, self.path)
        self.sub = sub

    def active(self):
        return self.sub.get("expiry", 0) > time.time()

    def subscribe(self, params, remove):
        delivery = params["delivery"]
        url = delivery["url"]
        valid_target(url)
        if params["name"] != EVENT["name"] or params.get("arguments", {}) != {} or delivery["mode"] != "webhook":
            raise ValueError("Invalid event subscription")
        identity = json.dumps([self.owner, url, EVENT["name"], {}]).encode()
        sid = hashlib.sha256(identity).hexdigest()
        with self.lock:
            current = self.sub
            if remove:
                if current.get("id") == sid:
                    self.persist({})
                return {}
            if self.active() and current["id"] != sid:
                raise ValueError("Unsubscribe the first dot before changing it")
            ttl = params.get("ttlMs")
            if ttl is not None and (type(ttl) is not int or ttl <= 0):
                raise ValueError("Invalid expiration")
            seconds = min(ttl or 86_400_000, 86_400_000) / 1000
            expiry = time.time() + seconds
            sub = dict(owner=self.owner, id=sid, url=url, expiry=expiry, secret=delivery["secret"])
            sign(sub["secret"], b"")
            if self.active() and current["secret"] != sub["secret"]:
                sub.update(previous=current["secret"], rotateUntil=time.time() + 60)
            if (not self.active() or current["secret"] != sub["secret"] or
                    current["verified"] < time.time() - 300):
                try:
                    deliver(sub, {"type": "verification", "challenge": secrets.token_hex(32)})
                except (OSError, ValueError, client.HTTPException, TypeError, AttributeError) as exc:
                    raise ConnectionError("Challenge failed") from exc
                sub["verified"] = time.time()
            else:
                sub = dict(current, expiry=expiry)
            self.persist(sub)
        return {"id": sid, "refreshBefore": utc(expiry), "cursor": None, "truncated": False}

    def mcp(self, method, p):
        if method == "initialize":
            version = p.get("protocolVersion")
            if version not in ("2025-03-26", "2025-06-18", "2025-11-25"):
                version = "2025-11-25"
            return {"protocolVersion": version, "capabilities": {"tools": {}, "events": {}},
                    "serverInfo": {"name": "Orchestrator questions", "version": "1.0"}}
        if method == "ping":
            return {}
        if method == "events/list":
            return {"events": [EVENT]}
        if method in ("events/subscribe", "events/unsubscribe"):
            return self.subscribe(p, method == "events/unsubscribe")
        if method == "tools/list":
            return {"tools": [TOOL]}
        if method == "tools/call" and p["name"] == TOOL["name"]:
            args = p["arguments"]
            qid, answer = args["question_id"], args["answer"]
            if (set(args) != {"question_id", "answer"} or not isinstance(answer, str)
                    or not answer.strip() or len(answer) > 32000 or "\0" in answer):
                raise ValueError("Invalid answer")
            with self.lock:
                pending = self.questions.get(qid)
                valid = (pending and self.active() and pending["sid"] == self.sub["id"]
                         and pending.get("answer", answer) == answer)
                if valid:
                    pending["answer"] = answer
                    pending["ready"].set()
            return {"content": [{"type": "text", "text": "Delivered" if valid else "Question unavailable"}],
                    "isError": not valid}
        raise LookupError("Unknown method")

    def ask(self, body):
        with self.lock:
            if body == {"test": True}:
                return {"subscribed": self.active()}
            question = body.get("task")
            if (set(body) != {"task"} or not isinstance(question, str) or not question.strip()
                    or len(question) > 24000 or not self.active() or len(self.questions) >= 4):
                raise ValueError("Question unavailable")
            sub = self.sub
            qid = secrets.token_hex(16)
            pending = self.questions[qid] = {"ready": threading.Event(), "sid": sub["id"]}
        try:
            deliver(sub, dict(eventId=qid, name=EVENT["name"], timestamp=utc(time.time()),
                              data={"question_id": qid, "question": question}, cursor=None))
            if not pending["ready"].wait(145):
                return {"error": "No reply"}
            return {"answer": pending["answer"]}
        finally:
            with self.lock:
                self.questions.pop(qid, None)

    def rpc(self, body):
        if body.get("jsonrpc") != "2.0" or not isinstance(body.get("method"), str):
            raise ValueError("Invalid request")
        if "id" not in body:
            return None
        packet = {"id": body["id"], "jsonrpc": "2.0"}
        try:
            packet["result"] = self.mcp(body["method"], body.get("params", {}))
        except ConnectionError:
            packet["error"] = {"code": -32015, "message": "Callback verification failed",
                               "data": {"reason": "challenge_failed"}}
        except (KeyError, ValueError, TypeError, AttributeError):
            packet["error"] = {"code": -32602, "message": "Invalid parameters or subscription"}
        except LookupError:
            packet["error"] = {"code": -32601, "message": "Unknown method"}
        return packet

    def __call__(self, env, start_response):
        path = env["PATH_INFO"]
        def send(status, obj):
            raw = json.dumps(obj).encode() if obj is not None else b""
            start_response(status, [("Content-Type", "application/json"), ("Cache-Control", "no-store"),
                                    ("Content-Length", str(len(raw)))])
            return [raw]
        bearer = env.get("HTTP_AUTHORIZATION", "")
        if (path not in self.auth or not bearer.isascii()
                or not hmac.compare_digest(bearer, self.auth[path])):
            return send("401 Unauthorized", {})
        if env.get("REQUEST_METHOD") != "POST":
            return send("405 Method Not Allowed", {})
        try:
            length = int(env["CONTENT_LENGTH"])
            if not 0 < length <= 262144:
                return send("413 Content Too Large", {})
            body = json.loads(env["wsgi.input"].read(length))
            if not isinstance(body, dict):
                raise ValueError("Invalid payload")
            answer = self.rpc(body) if path == "/mcp" else self.ask(body)
            return send("202 Accepted" if answer is None else "200 OK", answer)
        except (ValueError, TypeError, KeyError, RecursionError, AttributeError):
            return send("400 Bad Request", {"error": "Invalid request or subscription"})
        except (OSError, client.HTTPException):
            return send("502 Bad Gateway", {"error": "Bridge delivery failed"})


def create_app():
    return Bridge(os.environ["DOT_STATE_FILE"], os.environ["DOT_APP_KEY"], os.environ["DOT_PROXY_KEY"])
