"""Actual subprocess pipes and isolated directories, without model accounts."""
import json
import os
from pathlib import Path
import sys
import threading
import time

import pytest

from engine.protocols import execute, MODERN


PEER = Path(__file__).parent / "fixtures/protocol_peer.py"
PROMPT = 'α "hello"\n{cwd} & echo hi'


def run(cwd, mode, options=None, cancel=None, emit=None):
    kind = "acp" if mode.startswith("acp") or mode == "permission" else "mcp"
    return execute(kind, [sys.executable, "-I", str(PEER.absolute()), mode], str(cwd), PROMPT,
                   {"timeout": 10, **(options or {})}, cancel or threading.Event(), emit or (lambda _: None))


@pytest.mark.parametrize("mode", ["mcp", "modern"])
def test_mcp_stdio(tmp_path, mode):
    chunks = []
    options = {"protocolVersion": MODERN} if mode == "modern" else {}
    assert run(tmp_path, mode, options, emit=chunks.append) == PROMPT
    assert chunks == ["working\n", PROMPT]


def test_mcp_pagination_and_single_pass_templates(tmp_path):
    args = {"parts": [{"message": "Task {prompt}"}, True, 123], "path": "{cwd}"}
    result = run(tmp_path, "paged", {"tool": "second", "arguments": args})
    assert json.loads(result) == {"parts": [{"message": "Task " + PROMPT}, True, 123],
                                  "path": str(tmp_path.resolve())}


def test_mcp_does_not_guess_tool(tmp_path):
    with pytest.raises(ValueError, match="first, second"):
        run(tmp_path, "ambiguous")
    assert not (tmp_path / "called").exists()


def test_acp_session_and_text_stream(tmp_path):
    chunks = []
    assert run(tmp_path, "acp", emit=chunks.append) == "answer: " + PROMPT
    assert chunks == ["Read sample\n", "answer: ", PROMPT]


@pytest.mark.parametrize("mode", ["permission", "elicitation"])
def test_denies_client_actions(tmp_path, mode):
    if mode == "permission":
        assert run(tmp_path, mode) == "Continuing without permission"
    else:
        with pytest.raises(ValueError, match="denied"):
            run(tmp_path, mode)
    assert (tmp_path / "denied").exists()


@pytest.mark.parametrize(("mode", "error"), [
    ("acp-refusal", "refusal"), ("tool-error", "task failed"),
    ("error", "sign in first"), ("wrong-id", "response id"),
    ("oversized", "1 MiB"), ("broken", "Invalid JSON"),
])
def test_errors(tmp_path, mode, error):
    with pytest.raises(ValueError, match=error):
        run(tmp_path, mode)


def test_timeout(tmp_path):
    with pytest.raises(ValueError, match="timeout"):
        run(tmp_path, "hang", {"timeout": 0.3})


class Cancellation(threading.Event):
    def on_cancel(self, callback):
        self.callback = callback

    def set(self):
        super().set()
        self.callback()


@pytest.mark.parametrize("mode", ["mcp-stop", "acp-stop"])
def test_stop_sends_notification_and_reaps_descendants(tmp_path, mode):
    cancel = Cancellation()
    started = time.monotonic()
    with pytest.raises(ValueError, match="Cancelled"):
        run(tmp_path, mode, cancel=cancel, emit=lambda _: cancel.set())
    assert time.monotonic() - started < 10
    assert (tmp_path / "cancelled").exists()
    pid = int((tmp_path / "pid").read_text())
    if os.name == "nt":
        import _winapi
        try:
            handle = _winapi.OpenProcess(_winapi.SYNCHRONIZE, False, pid)
        except OSError as exc:
            assert exc.winerror == 87  # PID no longer exists
        else:
            try:
                assert _winapi.WaitForSingleObject(handle, 3000) == _winapi.WAIT_OBJECT_0
            finally:
                _winapi.CloseHandle(handle)
    else:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return
        # A killed grandchild may briefly wait for init to reap it.
        state = Path(f"/proc/{pid}/stat")
        if state.exists():
            assert state.read_text().split(") ")[-1].startswith("Z")
