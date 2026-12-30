"""Offline test doubles only. scripts/voice_check.py exercises System.Speech without a mic."""
from io import BytesIO
from queue import Queue
from types import SimpleNamespace
import threading

import pytest

from engine import voice


@pytest.fixture
def call(monkeypatch):
    events = []
    callbacks = Queue()
    ipc = Queue()
    ended = threading.Event()

    class Input(BytesIO):
        def write(self, data):
            ipc.put(data)
            return len(data)

    class Output(BytesIO):
        def readline(self, limit):
            ended.wait(5)
            return b""

    service = SimpleNamespace(post=callbacks.put, emit=lambda name, data: events.append((name, data)))
    child = SimpleNamespace(stdin=Input(), stdout=Output(), wait=lambda timeout: ended.wait(timeout))
    monkeypatch.setattr(voice, "_spawn", lambda: (child, ended.set))

    def send(action, session="one", **params):
        return voice.voice_control(service, dict(session=session, action=action, **params))

    try:
        yield service, send, events, ipc, ended
    finally:
        if getattr(service, "speech", None):
            service.speech.close()


def test_start_requires_confirmation_and_session(call):
    service, send, _, _, ended = call
    with pytest.raises(ValueError, match="Confirm"):
        send("start")
    with pytest.raises(ValueError, match="identifier"):
        send("start", session="", confirmed=True)
    assert not getattr(service, "voice_active", False)
    send("start", confirmed=True)
    first = service.speech
    send("start", confirmed=True)
    assert service.speech is first and service.voice_active
    with pytest.raises(ValueError, match="End"):
        send("start", session="two", confirmed=True)
    assert not send("end", session="two") and not ended.is_set()
    assert send("end") and ended.is_set() and not service.voice_active
    assert not send("end")


def test_mute_late_transcript_and_scrub(call):
    service, send, events, ipc, _ = call
    send("start", confirmed=True)
    session = service.speech
    session._event("listening", "")
    session._event("heard", "status")
    assert events[-1] == ("voice.transcript", {"session": "one", "text": "status"})
    send("mute")
    assert b'"mute"' in ipc.get(timeout=2)
    session._event("heard", "silenced")
    assert len(events) == 2
    send("unmute")
    assert b'"unmute"' in ipc.get(timeout=2)
    session._event("heard", "token=do-not-send")
    assert events[-1][1]["text"] == "[withheld]"
    send("speak", text="command\n'$(#)\nRésumé")
    assert ipc.get(timeout=2).count(b"\n") == 1
    send("speak", text="Bearer credential")
    assert b"[withheld]" in ipc.get(timeout=2)
    send("end")
    session._event("heard", "too late")
    assert events[-1][1]["state"] == "ended"


@pytest.mark.parametrize("state", ["ended", "error"])
def test_idle_or_device_error_releases_speech_child(call, state):
    service, send, events, _, ended = call
    send("start", confirmed=True)
    service.speech._event(state, "microphone")
    assert events[-1][1]["state"] == state
    if state == "error":
        assert "microphone" in events[-1][1]["error"]
    assert ended.is_set() and not service.voice_active
    with pytest.raises(ValueError, match="Start"):
        send("speak", text="stale")


def test_queued_timeout_after_listening_cannot_end_an_active_call(call):
    service, send, events, _, ended = call
    send("start", confirmed=True)
    session = service.speech
    session._event("listening", "")
    session._startup_timeout()
    assert service.voice_active and not ended.is_set()
    assert [e["state"] for _, e in events] == ["listening"]


def test_failed_start_releases_speech_and_ignores_late_events(call):
    service, send, events, _, ended = call
    send("start", confirmed=True)
    session = service.speech
    session._startup_timeout()
    session._event("listening", "")
    assert not service.voice_active and ended.is_set()
    assert [e["state"] for _, e in events] == ["error"]
