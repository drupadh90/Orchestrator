"""The callback transport and plugin use offline fixtures. No public listener."""
import base64
import hashlib
import hmac
import io
import json
import socket
from unittest.mock import Mock

import pytest

from scripts import dot_bridge as bridge


APP = "a" * 64
PROXY = "b" * 64
SECRET = "whsec_" + base64.b64encode(b"c" * 32).decode()
DELIVERY = {"mode": "webhook", "url": "https://example.invalid/response", "secret": SECRET}


def call(app, path, key, payload):
    raw = json.dumps(payload).encode()
    statuses = []
    body, = app({"PATH_INFO": path, "HTTP_AUTHORIZATION": "Bearer " + key,
                 "REQUEST_METHOD": "POST", "CONTENT_LENGTH": str(len(raw)),
                 "wsgi.input": io.BytesIO(raw)}, lambda status, headers: statuses.append(int(status[:3])))
    return statuses[0], json.loads(body or b"null")


def rpc(app, method, **params):
    status, result = call(app, "/mcp", PROXY, {"id": 1, "jsonrpc": "2.0", "method": method, "params": params})
    assert status == 200
    return result


def event(app, name="subscribe", **params):
    return rpc(app, "events/" + name, name="question.created", arguments={}, **params)


@pytest.fixture
def server(tmp_path):
    return bridge.Bridge(tmp_path / "state.json", APP, PROXY)


def test_subscription_and_reply_lifecycle(monkeypatch, server):
    assert call(server, "/ask", PROXY, {})[0] == call(server, "/mcp", APP, {})[0] == 401
    assert call(server, "/ask", APP, {"test": True}) == (200, {"subscribed": False})
    assert "events" in rpc(server, "initialize")["result"]["capabilities"]
    assert rpc(server, "events/list")["result"]["events"][0]["name"] == "question.created"
    assert rpc(server, "tools/list")["result"]["tools"][0]["name"] == "answer_question"
    deliveries = []

    def connect(host, port, timeout):
        conn = Mock()
        assert host == "example.invalid" and port == 443
        def receive(method, path, body, headers):
            assert (method, path) == ("POST", "/response")
            signed = (headers["webhook-id"] + "." + headers["webhook-timestamp"] + ".").encode() + body
            mac = hmac.new(b"c" * 32, signed, hashlib.sha256).digest()
            assert headers["webhook-signature"] == "v1," + base64.b64encode(mac).decode()
            sent = json.loads(body)
            deliveries.append(sent)
            if sent.get("type") == "verification":
                answer = {"challenge": sent["challenge"]}
            else:
                assert sent["data"]["question"] == "What is 2 plus 2?"
                args = {"question_id": sent["data"]["question_id"], "answer": "Four"}
                assert not rpc(server, "tools/call", name="answer_question", arguments=args)["result"]["isError"]
                answer = {}
            response = io.BytesIO(json.dumps(answer).encode())
            response.status = 200
            conn.getresponse.return_value = response
        conn.request.side_effect = receive
        return conn

    monkeypatch.setattr(bridge, "public_ip", lambda host: "203.0.113.42")
    monkeypatch.setattr(bridge.client, "HTTPSConnection", connect)
    created = event(server, delivery=DELIVERY)["result"]
    server = bridge.Bridge(server.path, APP, PROXY)
    assert event(server, delivery=DELIVERY)["result"]["id"] == created["id"]
    assert call(server, "/ask", APP, {"test": True}) == (200, {"subscribed": True})
    assert len(deliveries) == 1
    assert call(server, "/ask", APP, {"task": "What is 2 plus 2?"}) == (200, {"answer": "Four"})
    assert len(deliveries) == 2 and "Four" not in server.path.read_text()
    late = {"question_id": deliveries[-1]["eventId"], "answer": "new answer"}
    assert rpc(server, "tools/call", name="answer_question", arguments=late)["result"]["isError"]
    for _ in range(2):
        assert event(server, "unsubscribe", delivery={"mode": "webhook", "url": DELIVERY["url"]})["result"] == {}
    assert call(server, "/ask", APP, {"test": True})[1] == {"subscribed": False}


def test_expiry_and_secret_rotation(server, monkeypatch):
    sent = []
    monkeypatch.setattr(bridge, "deliver", lambda *args: sent.append(args))
    now = [1700000000]
    monkeypatch.setattr(bridge.time, "time", lambda: now[0])
    event(server, delivery=DELIVERY)
    event(server, delivery=dict(DELIVERY, secret="whsec_" + base64.b64encode(b"d" * 32).decode()), ttlMs=5000)
    assert sent[-1][0]["previous"] == SECRET
    now[0] += 6
    assert not server.active()


@pytest.mark.parametrize("address", ["127.0.0.1", "169.254.169.254", "::1", "::ffff:127.0.0.1",
                                    "fc00::2", "192.168.0.1", "224.0.0.1", "64:ff9b::7f00:1"])
def test_private_callbacks_rejected(monkeypatch, server, address):
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: [(0, 0, 0, "", (address, 443))])
    assert event(server, delivery=DELIVERY)["error"]["code"] == -32015
    assert not server.active()


@pytest.mark.parametrize("params", [dict(secret="bad"), dict(url="http://example.invalid"),
                                    dict(url="https://a:b@example.invalid"), dict(url="https://example.invalid:1234")])
def test_malformed_subscriptions_rejected(server, params):
    assert event(server, delivery=DELIVERY | params)["error"]["code"] == -32602
    assert not server.active()
