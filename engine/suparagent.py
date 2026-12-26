"""Suparagent's paired-script API. No approval or workspace-changing endpoints.

See https://github.com/Anil-matcha/suparagent/blob/main/docs/SETUP.md and
backend/app/services/{thread_stream,thread_runtime}.py in that repository.
The injected transport binds the credential to the endpoint and rejects redirects.
"""
from urllib.parse import urlsplit


def _threads(base):
    parsed = urlsplit(base)
    if (not parsed.hostname or parsed.username is not None or parsed.query or parsed.fragment
            or "\\" in base or any(char.isspace() for char in base)
            or not (parsed.scheme == "https" or parsed.scheme == "http"
                    and parsed.hostname in {"127.0.0.1", "localhost", "::1"})):
        raise ValueError("Use a Suparagent server root over HTTPS or local loopback HTTP")
    base = base.rstrip("/")
    return base + ("" if base.endswith("/api/v1") else "/api/v1") + "/threads"


def _id(obj, noun):
    value = obj.get("id") if isinstance(obj, dict) else None
    if type(value) is not int or not 0 < value < 2**63:
        raise ValueError(f"Suparagent returned an invalid {noun} ID")
    return value


def execute(base, prompt, cancel, emit, request, test=False):
    """Run one fresh server thread. Only a terminal event certifies completion."""
    threads = _threads(base)

    def check_cancel():
        if cancel.is_set():
            raise ValueError("Suparagent request cancelled")

    check_cancel()
    if test:
        # Confirm access without creating conversations or invoking paid tools.
        if not isinstance(request("GET", threads + "?limit=1"), list):
            raise ValueError("Unexpected Suparagent thread list")
        return "Suparagent thread access verified"
    if not prompt.strip() or len(prompt) > 100_000:
        raise ValueError("Suparagent requires a prompt of 1 to 100000 characters")
    thread = _id(request("POST", threads, {}), "thread")
    url = f"{threads}/{thread}"
    check_cancel()
    turn = _id(request("POST", url + "/turns", {"prompt_text": prompt}), "turn")
    final = None
    last_message = ""
    preview = False

    def receive(frame):
        nonlocal final, last_message, preview
        check_cancel()
        if not isinstance(frame, dict):
            raise ValueError("Invalid Suparagent event")
        if (type(frame.get("thread_id")) is not int or frame["thread_id"] != thread
                or type(frame.get("turn_id")) is not int or frame["turn_id"] != turn):
            return False
        data = frame.get("data")
        if not isinstance(data, dict):
            raise ValueError("Invalid Suparagent event body")
        event = frame.get("type")
        text = data.get("text")
        if event == "text.delta" and isinstance(text, str):
            preview = True
            emit(text)
        elif event == "assistant.message" and isinstance(text, str):
            if not data.get("incomplete"):
                last_message = text
            if not preview:
                emit(text)
            preview = False
        elif event == "approval.requested":
            emit(f"\nReview the approval request in Suparagent thread {thread}.\n")
        elif event in ("turn.completed", "turn.failed", "turn.cancelled", "turn.interrupted"):
            final = event, data
            return True
        return False

    try:
        check_cancel()
        request("GET", url + "/events/stream", event=receive)
        if not final:
            raise ValueError(f"Suparagent thread {thread} disconnected before completion")
    finally:
        if not final:
            # The server continues after clients disconnect. Never silently leave
            # a running task on cancellation, timeout or a broken event stream.
            try:
                request("POST", url + "/stop", {})
            except (ValueError, OSError):
                emit(f"\nCould not confirm Stop. Check Suparagent thread {thread}.\n")
    event, data = final
    if event != "turn.completed":
        reason = data.get("error") or data.get("error_code") or data.get("reason")
        detail = f" — {reason[:500]}" if isinstance(reason, str) else ""
        raise ValueError(f"Suparagent thread {thread} {event.split('.')[1]}{detail}")
    result = data.get("result") or last_message
    if not isinstance(result, str) or not result.strip():
        raise ValueError(f"Suparagent thread {thread} completed without an answer")
    return result
