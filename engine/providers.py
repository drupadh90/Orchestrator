"""Single-turn text APIs. See docs/providers.md for the wire contracts."""
import json
import re
import socket
import threading
from contextlib import closing, suppress
from http import client


_ENDPOINTS = {
    "openai": ("api.openai.com", "/v1/responses"),
    "xai": ("api.grok.com", "/v1/responses"),
    "anthropic": ("api.anthropic.com", "/v1/messages"),
    "gemini": ("generativelanguage.googleapis.com", "/v1beta/models/"),
    "openrouter": ("openrouter.ai", "/api/v1/chat/completions"),
    "ollama": ("127.0.0.1", "/api/chat"),
}
from engine import remote
PROVIDERS = frozenset(_ENDPOINTS) | remote.PROVIDERS
_TIMEOUT = 60
_LIMIT = 1024 * 1024
_active = {}
_lock = threading.Lock()


def _interrupt(cancel):
    with _lock:
        sock = _active.get(cancel)
        if sock is not None:
            with suppress(OSError):
                sock.shutdown(socket.SHUT_RDWR)


def abort(cancel: threading.Event):
    """Interrupt a blocking read, even while the server has sent no response."""
    cancel.set()
    _interrupt(cancel)


def _request(provider, model, prompt, key):
    if provider not in _ENDPOINTS:
        raise ValueError("Choose a supported API provider")
    if not isinstance(model, str) or not re.fullmatch(r"[\w@][\w@.:/~+-]{0,255}", model):
        raise ValueError("Enter a model identifier without spaces or URLs")
    if not isinstance(prompt, str) or not prompt.strip():
        raise ValueError("Enter a prompt")
    if provider != "ollama" and (not isinstance(key, str) or not re.fullmatch(r"[!-~]{1,8192}", key)):
        raise ValueError("Set a valid API key for this provider")
    host, path = _ENDPOINTS[provider]
    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    messages = [{"role": "user", "content": prompt}]
    if provider == "gemini":
        model = model.removeprefix("models/")
        if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]*", model):
            raise ValueError("Enter a Gemini model name")
        path += model + ":generateContent"
        headers["x-goog-api-key"] = key
        data = {"contents": [{"role": "user", "parts": [{"text": prompt}]}]}
    elif provider == "anthropic":
        headers.update({"x-api-key": key, "anthropic-version": "2026-10-21"})
        data = {"model": model, "messages": messages, "max_tokens": 4096}
    elif provider == "ollama":
        data = {"model": model, "messages": messages, "stream": False}
    else:
        headers["Authorization"] = "Bearer " + key
        data = ({"model": model, "messages": messages} if provider == "openrouter" else
                {"model": model, "input": prompt, "store": False})
    return host, path, headers, json.dumps(data, ensure_ascii=False).encode()


def _text(provider, data):
    if data.get("error"):
        raise ValueError("Provider returned an error. Check the model and account settings.")
    incomplete = "Model did not finish. Check for a refusal or shorten the prompt."
    if provider in ("openai", "xai"):
        if data.get("status", "completed") != "completed":
            raise ValueError(incomplete)
        parts = []
        for message in data["output"]:
            if message.get("type") == "message" and message.get("role") == "assistant":
                for part in message["content"]:
                    if part["type"] == "refusal":
                        raise ValueError(incomplete)
                    if part["type"] == "output_text":
                        parts.append(part["text"])
        text = "\n".join(parts)
    elif provider == "anthropic":
        if data.get("stop_reason", "end_turn") not in ("end_turn", "stop_sequence"):
            raise ValueError(incomplete)
        text = "\n".join(part["text"] for part in data["content"] if part["type"] == "text")
    elif provider == "gemini":
        choice = data["candidates"][0]
        if choice.get("finishReason", "STOP") != "STOP":
            raise ValueError(incomplete)
        text = "".join(part["text"] for part in choice["content"]["parts"]
                       if "text" in part and not part.get("thought"))
    elif provider == "openrouter":
        choice = data["choices"][0]
        if choice.get("finish_reason", "stop") != "stop" or choice.get("error"):
            raise ValueError(incomplete)
        text = choice["message"]["content"]
    else:
        if not data.get("done", True) or data.get("done_reason", "stop") != "stop":
            raise ValueError(incomplete)
        text = data["message"]["content"]
    if not isinstance(text, str) or not text.strip():
        raise ValueError("Provider returned no text")
    return text.strip()


def _exchange(provider, model, prompt, key, cancel, timeout):
    host, path, headers, body = _request(provider, model, prompt, key)
    if len(body) > _LIMIT:
        raise ValueError("Prompt exceeds the 1 MiB request limit")
    # Direct connections never follow redirects or forward headers to proxies.
    conn = (client.HTTPConnection(host, 11434, timeout=_TIMEOUT) if provider == "ollama"
            else client.HTTPSConnection(host, timeout=_TIMEOUT))
    with closing(conn):
        conn.connect()
        with _lock:
            _active[cancel] = conn.sock
        if cancel.is_set() or timeout.is_set():
            raise ValueError("Request interrupted")
        conn.request("POST", path, body=body, headers=headers)
        with conn.getresponse() as response:
            if response.status != 200:
                reason = {
                    400: "Check model and input", 401: "Check API key", 402: "Check billing",
                    403: "Check provider permissions", 404: "Check model availability",
                    429: "Rate limit or quota reached",
                }.get(response.status, "Request rejected")
                raise ValueError(f"{provider} HTTP {response.status}. {reason}.")
            raw = response.read(_LIMIT + 1)
    if len(raw) > _LIMIT:
        raise ValueError("Model response exceeds the 1 MiB display limit")
    answer = _text(provider, json.loads(raw))
    if key and key in answer:
        raise ValueError("Response withheld because it contained an API credential")
    return answer


def generate(provider: str, model: str, prompt: str, key: str, cancel: threading.Event) -> str:
    """Never put network exceptions, credentials or raw server errors in a log."""
    if cancel.is_set():
        raise ValueError("Request cancelled")
    timeout = threading.Event()

    def expire():
        timeout.set()
        _interrupt(cancel)

    # Per-socket timeouts alone won't bound a slow trickle of response bytes.
    timer = threading.Timer(_TIMEOUT, expire)
    timer.daemon = True
    timer.start()
    try:
        answer = _exchange(provider, model, prompt, key, cancel, timeout)
    except TimeoutError:
        timeout.set()
    except (client.HTTPException, OSError):
        if not (timeout.is_set() or cancel.is_set()):
            raise ValueError("Cannot reach Ollama on port 11434" if provider == "ollama"
                             else "Could not connect securely to the API provider") from None
    except (json.JSONDecodeError, UnicodeError, AttributeError, KeyError, IndexError, TypeError,
            RecursionError):
        raise ValueError("Unexpected response format from API provider") from None
    finally:
        timer.cancel()
        with _lock:
            _active.pop(cancel, None)
        if cancel.is_set():
            raise ValueError("Request cancelled") from None
        if timeout.is_set():
            raise ValueError("Model request timed out after 60 seconds") from None
    return answer


def list_models(provider, endpoint, key, cancel):
    if provider.startswith("compatible"):
        base, _ = remote.parts(provider, endpoint + " | list")
        url = base + "/models"
    elif provider == "deepseek":
        url = "https://api.deepseek.com/models"
    elif provider == "ollama":
        url = "http://127.0.0.1:11434/api/tags"
    elif provider in _ENDPOINTS:
        host, path = _ENDPOINTS[provider]
        url = "https://" + host + ("/v1beta/models" if provider == "gemini" else
                                  "/api/v1/models" if provider == "openrouter" else "/v1/models")
    else:
        raise ValueError("This service has no model catalog")
    request = remote.Transport(provider, url, key, cancel)
    if provider in ("gemini", "anthropic"):
        request.headers.pop("Authorization", None)
        request.headers["x-goog-api-key" if provider == "gemini" else "x-api-key"] = key
        if provider == "anthropic":
            request.headers["anthropic-version"] = "2026-10-21"
    timer = threading.Timer(_TIMEOUT, request.expire)
    timer.daemon = True
    timer.start()
    try:
        body = request("GET", url)
        named = provider in ("ollama", "gemini")
        names = set()
        from engine.config import SENSITIVE
        for row in body.get("models" if named else "data", []):
            name = row.get("name" if named else "id")
            if (isinstance(name, str) and re.fullmatch(r"[\w@][\w@.:/~+-]{0,255}", name)
                    and not SENSITIVE.search(name) and not (key and key in name)):
                names.add(name.removeprefix("models/") if provider == "gemini" else name)
        if not names:
            raise ValueError("No models reported. Check access or enter a model ID manually.")
        return sorted(names)[:1000]
    finally:
        timer.cancel()


def preview(params):
    """Run only a user-initiated check. No saved credential, profile or connection mutation."""
    from engine.models import Cancellation
    from engine.config import SENSITIVE
    from uuid import uuid4
    provider, key = params["provider"], params.get("key", "")
    if provider not in PROVIDERS:
        raise ValueError("Choose a supported service")
    if provider in remote.LOCAL or provider == "ollama":
        key = ""
    elif not isinstance(key, str) or not re.fullmatch(r"[!-~]{1,1280}", key):
        raise ValueError("Enter a key for this check (1–1,280 printable ASCII characters, no spaces).")
    model = params.get("model", "").strip()
    if SENSITIVE.search(model) or len(model) > 180:
        raise ValueError("Use a credential-free address and model ID up to 180 characters in total")
    cancel = Cancellation()
    try:
        if params["action"] == "model-list":
            return dict(models=list_models(provider, model, key, cancel))
        if params.get("confirmed") is not True:
            raise ValueError("Confirm this test request first")
        # Keep the pre-save probe identical to Connect / Test. Ending
        # the instruction with punctuation made real models echo "OK.".
        from engine.runs import TEST
        prompt = TEST
        if provider in remote.PROVIDERS:
            result = remote.execute(dict(provider=provider, model=model), prompt, key, cancel,
                                    lambda _: None, dict(test=True, id=uuid4().hex), {})
        else:
            result = generate(provider, model, prompt, key, cancel)
        if provider == "grok-bot":
            return dict(message="Submitted. HTTP 200 receipt only. Check the Grok Bot chat for results.")
        if provider in remote.CLOUD or provider in ("suparagent", "chatgpt-dots") or provider.startswith("mcp-"):
            return dict(message="Access check passed. Run a task after saving to verify the full route.")
        if not isinstance(result, str) or result.strip() != "OK":
            raise ValueError("A response arrived but did not match the expected OK. Check the model and retry.")
        return dict(message="Connection verified. The model replied OK.")
    except (OSError, client.HTTPException, TypeError, AttributeError, KeyError, IndexError,
            json.JSONDecodeError, UnicodeError, RecursionError):
        raise ValueError("Could not read the service response. Check endpoint and access.") from None
    except ValueError as exc:
        # A remote MCP peer can supply error messages. Never send those back through this RPC.
        if provider.startswith("mcp-") or (key and key in str(exc)):
            raise ValueError("Service check failed. Verify the endpoint, key and tool name.") from None
        raise
