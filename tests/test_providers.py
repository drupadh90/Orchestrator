"""Offline transport assertions. No provider or localhost service is contacted."""
import json
import threading
from contextlib import nullcontext
from unittest.mock import Mock

import pytest

from engine import providers


SECRET = "fake-value-for-test"
PROMPT = "Hello, Ω"
RESPONSES = {"status": "completed", "output": [
    {"type": "reasoning", "text": "not visible"},
    {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": "OK"}]},
]}


@pytest.fixture
def transport(monkeypatch):
    response = Mock(status=200)
    response.read.return_value = json.dumps(RESPONSES).encode()
    factory = Mock()
    factory.return_value.getresponse.return_value = nullcontext(response)
    monkeypatch.setattr(providers.client, "HTTPConnection", factory)
    monkeypatch.setattr(providers.client, "HTTPSConnection", factory)
    return factory, response


def ask(provider="openai", model="sample", key=SECRET, cancel=None):
    return providers.generate(provider, model, PROMPT, key, cancel or threading.Event())


@pytest.mark.parametrize("provider,host,path,header,data", [
    ("openai", "api.openai.com", "/v1/responses", "Authorization", RESPONSES),
    ("xai", "api.grok.com", "/v1/responses", "Authorization", RESPONSES),
    ("anthropic", "api.anthropic.com", "/v1/messages", "x-api-key",
     {"content": [{"type": "thinking"}, {"type": "text", "text": "OK"}]}),
    ("gemini", "generativelanguage.googleapis.com", "/v1beta/models/sample:generateContent",
     "x-goog-api-key", {"candidates": [{"content": {"parts": [
         {"thought": True, "text": "internal"}, {"text": "O"}, {"text": "K"}]}}]}),
    ("openrouter", "openrouter.ai", "/api/v1/chat/completions", "Authorization",
     {"choices": [{"message": {"content": "OK"}}]}),
    ("ollama", "127.0.0.1", "/api/chat", None, {"done": True, "message": {"content": "OK"}}),
])
def test_contracts(provider, host, path, header, data, transport):
    factory, response = transport
    response.read.return_value = json.dumps(data).encode()
    assert ask(provider, key=SECRET if header else "") == "OK"
    factory.assert_called_once_with(host, *((11434,) if not header else ()), timeout=60)
    call = factory.return_value.request.call_args
    assert call.args == ("POST", path)
    headers, encoded = call.kwargs["headers"], call.kwargs["body"]
    assert SECRET.encode() not in encoded
    if header:
        assert headers[header] == ("Bearer " if header == "Authorization" else "") + SECRET
    else:
        assert set(headers) == {"Content-Type", "Accept"}
    body = json.loads(encoded)
    if provider in ("openai", "xai"):
        assert body == {"model": "sample", "input": PROMPT, "store": False}
    elif provider == "gemini":
        assert body["contents"][0]["parts"] == [{"text": PROMPT}]
    else:
        assert body["messages"] == [{"role": "user", "content": PROMPT}]
        if provider == "anthropic":
            assert body["max_tokens"] > 0 and headers["anthropic-version"] == "2026-10-21"
        if provider == "ollama":
            assert body["stream"] is False
    factory.return_value.close.assert_called_once()
    response.read.assert_called_once_with(1024 * 1024 + 1)


@pytest.mark.parametrize("status", [302, 307, 400, 401, 403, 404, 429, 503])
def test_errors_and_redirects_do_not_disclose_credentials(status, transport):
    factory, response = transport
    response.status = status
    response.reason = SECRET
    response.read.return_value = SECRET.encode()
    with pytest.raises(ValueError, match=str(status)) as err:
        ask()
    assert SECRET not in str(err.value)
    response.read.assert_not_called()
    factory.assert_called_once()


@pytest.mark.parametrize("provider,data", [
    ("openai", {"error": {"message": SECRET}}),
    ("openai", dict(RESPONSES, status="incomplete")),
    ("anthropic", {"stop_reason": "refusal", "content": [{"type": "text", "text": "OK"}]}),
    ("gemini", {"candidates": [{"finishReason": "SAFETY"}]}),
    ("openrouter", {"choices": [{"message": {"content": SECRET}}]}),
    ("ollama", {"done": False, "message": {"content": "OK"}}),
    ("xai", {"output": []}),
])
def test_invalid_or_sensitive_responses(provider, data, transport):
    _, response = transport
    response.read.return_value = json.dumps(data).encode()
    with pytest.raises(ValueError) as err:
        ask(provider)
    assert SECRET not in str(err.value)


@pytest.mark.parametrize("body", [b"invalid JSON", b"[" * 100000, b"x" * (1024 * 1024 + 1)])
def test_malformed_or_oversized(body, transport):
    transport[1].read.return_value = body
    with pytest.raises(ValueError):
        ask()


def test_validation_precedes_transport(transport):
    for kwargs in ({"key": ""}, {"key": "\n"}, {"provider": "other"},
                   {"provider": "gemini", "model": "../evil"}):
        with pytest.raises(ValueError):
            ask(**kwargs)
    transport[0].assert_not_called()


def test_stop_interrupts_live_socket(transport):
    factory, response = transport
    cancel = threading.Event()

    def stop(_):
        providers.abort(cancel)
        raise OSError(SECRET)

    response.read.side_effect = stop
    with pytest.raises(ValueError, match="cancelled"):
        ask(cancel=cancel)
    factory.return_value.sock.shutdown.assert_called_once()
    assert cancel not in providers._active
    with pytest.raises(ValueError, match="cancelled"):
        ask(cancel=cancel)
    factory.assert_called_once()


@pytest.mark.parametrize("exc", [OSError(SECRET), TimeoutError(SECRET)])
def test_network_failure_is_safe(exc, transport):
    transport[0].return_value.connect.side_effect = exc
    with pytest.raises(ValueError) as err:
        ask()
    assert SECRET not in str(err.value)
