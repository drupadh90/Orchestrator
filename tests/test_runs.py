import subprocess
import sys
from pathlib import Path

import pytest

from engine.service import Service
from engine.runs import tail


@pytest.fixture
def local(tmp_path, monkeypatch):
    monkeypatch.setattr("engine.agents.detect", lambda: [])
    events = []
    worker = Service(tmp_path, lambda m, p: events.append((m, p)))
    script = tmp_path / "fake.py"
    script.write_text("import sys\nprint('OK' if sys.argv[1]=='Reply with exactly: OK' else sys.argv[1])")
    worker.call("agent.save", dict(name="Tester", template=f'"{sys.executable}" "{script}" {{prompt}}'))
    return worker, events


def test_roundtrip(local):
    worker, events = local
    run = worker.call("agent.test", {"id": "tester"})
    spec = next(data for name, data in events if name == "pty.start")
    result = subprocess.run(spec["argv"], cwd=spec["cwd"], capture_output=True, timeout=5)
    Path(spec["log"]).write_bytes(result.stdout)
    worker.call("pty.exit", {"id": run["id"], "code": result.returncode})
    assert worker.agent("tester")["connected"]
    assert worker.call("run.log", {"id": run["id"]}) == "OK"


def test_false_success_and_stopping(local):
    worker, events = local
    run = worker.call("agent.test", {"id": "tester"})
    worker.call("run.stop", {"id": run["id"]})
    assert events[-1] == ("pty.stop", {"id": run["id"]})
    worker.log(run).write_text("not OK")
    worker.call("pty.exit", {"id": run["id"], "code": 0})
    assert not worker.agent("tester")["connected"]
    assert "not OK" in worker.run(run["id"])["error"]


def test_ansi_and_memory_limit(tmp_path):
    log = tmp_path / "run.log"
    log.write_bytes(b"\x1b[32mline\x1b[0m\r\n" * 100000)
    assert tail(log).splitlines() == ["line"] * 2000


def test_rejects_secret_env(local):
    with pytest.raises(ValueError, match="secrets"):
        local[0].call("agent.save", dict(name="bad", template="x {prompt}", env={"API_KEY": "example"}))
