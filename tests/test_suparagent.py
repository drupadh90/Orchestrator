"""Offline paired-script and SSE fixtures matching the Suparagent thread API."""
from threading import Event

import pytest

from engine.suparagent import execute


BASE = "https://suparagent.example"
THREADS = BASE + "/api/v1/threads"


def frame(kind, **data):
    return {"thread_id": 12, "turn_id": 34, "type": kind, "data": data}


class Server:
    def __init__(self, *events, thread=12, turn=34):
        self.events = events
        self.thread = thread
        self.turn = turn
        self.calls = []
        self.log = []
        self.cancel = Event()
        self.stop_error = False

    def run(self, base=BASE, prompt="Task", test=False):
        return execute(base, prompt, self.cancel, self.log.append, self.request, test=test)

    def request(self, method, url, data=None, event=None):
        self.calls.append((method, url, data))
        if url == THREADS + "?limit=1":
            return [{"title": "private conversation"}]
        if url == THREADS:
            return {"id": self.thread, "url": "https://ignored.example"}
        if url == THREADS + "/12/turns":
            return {"id": self.turn, "status": "running"}
        if url == THREADS + "/12/events/stream":
            for item in self.events:
                if item == "cancel":
                    self.cancel.set()
                    item = frame("text.delta", text="do not emit")
                if event(item):
                    return item
            return None
        assert url == THREADS + "/12/stop"
        if self.stop_error:
            raise ValueError("server unreachable")
        return {"turn_id": 34}


def test_credential_check_reads_one_page_without_creating_or_displaying_a_thread():
    server = Server()
    assert server.run(base=BASE + "/api/v1/", test=True) == "Suparagent thread access verified"
    assert server.calls == [("GET", THREADS + "?limit=1", None)]
    assert not server.log


def test_stream_tracks_the_exact_turn_and_never_auto_approves():
    server = Server(
        {"type": "runtime.status", "thread_id": 12, "data": {"state": "lagged"}},
        frame("turn.completed", result="wrong thread") | {"thread_id": 999},
        frame("turn.completed", result="wrong turn") | {"turn_id": 999},
        frame("text.delta", text="Hello ", mode="replace"),
        frame("text.delta", text="there", mode="append"),
        frame("assistant.message", text="Hello there"),
        frame("approval.requested", approval_id="untrusted", input="private content"),
        frame("turn.completed", status="succeeded", result="Final answer"),
        frame("text.delta", text="late"),
    )
    assert server.run() == "Final answer"
    assert server.log == ["Hello ", "there", "\nReview the approval request in Suparagent thread 12.\n"]
    assert server.calls == [
        ("POST", THREADS, {}),
        ("POST", THREADS + "/12/turns", {"prompt_text": "Task"}),
        ("GET", THREADS + "/12/events/stream", None),
    ]


def test_durable_assistant_message_when_no_preview_or_result():
    server = Server(frame("assistant.message", text="agent answer"), frame("turn.completed"))
    assert server.run() == "agent answer"
    assert server.log == ["agent answer"]


@pytest.mark.parametrize("kind", ["failed", "interrupted", "cancelled"])
def test_failed_turn_is_never_reported_as_completed(kind):
    server = Server(frame("turn." + kind, error="provider error", result="partial answer"))
    with pytest.raises(ValueError, match="provider error"):
        server.run()
    assert len(server.calls) == 3


def test_cancel_requests_remote_stop_and_warns_if_unconfirmed():
    server = Server("cancel")
    server.stop_error = True
    with pytest.raises(ValueError, match="cancelled"):
        server.run()
    assert server.calls[-1] == ("POST", THREADS + "/12/stop", {})
    assert server.log == ["\nCould not confirm Stop. Check Suparagent thread 12.\n"]


def test_disconnection_without_a_terminal_event_stops_the_thread():
    server = Server(frame("assistant.message", text="partial answer"))
    with pytest.raises(ValueError, match="before completion"):
        server.run()
    assert server.calls[-1][1] == THREADS + "/12/stop"


@pytest.mark.parametrize("thread", [True, 0, "//other.example", "foo/../admin"])
def test_never_follow_ids_as_urls(thread):
    server = Server(thread=thread)
    with pytest.raises(ValueError, match="invalid thread ID"):
        server.run()
    assert len(server.calls) == 1


@pytest.mark.parametrize("base", ["http://public.example", "https://user@host", "https://host?key=bad"])
def test_reject_unsafe_endpoint_before_network_use(base):
    server = Server()
    with pytest.raises(ValueError, match="server root"):
        server.run(base)
    assert server.calls == []
