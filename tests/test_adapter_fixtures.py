"""Manifest-level tests exercise real local processes without any agent accounts.

The harness stands in for the Rust PTY by consuming the emitted argv, writing
stdout to the requested log and relaying Stop and exit. The Rust suite checks
the Windows job object and terminal transport themselves.
"""
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
from queue import Queue

import pytest

from engine import agents, projects
from engine.service import Service


FIXTURES = Path(__file__).resolve().parent / "fixtures"
PROMPT = 'Check "A&B" > %PATH% $(pwd) | $HOME\nKeep {cwd} and {model} literal.'
LOCAL = agents.runnable(agents.BUILTINS)
USER_JSONL = dict(
    id="fixture-jsonl", name="Fixture JSONL", aliases=[], kind="custom",
    detect="fixture-jsonl", version=["fixture-jsonl", "--version"], install=[],
    installUrl="https://example.invalid/fixture", auth="none",
    template="fixture-jsonl --model {model} --project {cwd} --ask {prompt}", model="example",
    stream="jsonl", extract="json-field", field="answer.text", cancel="process-tree",
    capabilities=["chat", "reports"], source="https://example.invalid/fixture", checked="2026-12-27",
    status="fixture-tested", notes="Synthetic test fixture",
)


@pytest.fixture(params=[*LOCAL, USER_JSONL], ids=lambda item: item["id"])
def adapter(request, tmp_path, monkeypatch):
    item = request.param
    bin_dir = tmp_path / "fake tools"
    bin_dir.mkdir()
    monkeypatch.setenv("PATH", str(bin_dir))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setattr(agents, "locations", lambda _: ())
    assert agents._probe(item)["status"] == "not installed"

    name = item["detect"]
    # Production launches filter the environment. Opt the test peer into only
    # these synchronization variables without weakening the real policy.
    base_env = agents.cli_environment
    monkeypatch.setenv("ORCH_FIXTURE_PRODUCT", name)
    monkeypatch.setattr(agents, "cli_environment",
                        lambda *a, **kw: base_env(*a, **kw) | {
                            k: v for k, v in os.environ.items() if k.startswith("ORCH_FIXTURE_")})

    if os.name == "nt":
        # Probes get a harmless fixed reply. Reproduce the npm wrapper layout
        # with Python as the stand-in interpreter. Prompt data never enters cmd.
        script = bin_dir / "node_modules" / name / "fixture.py"
        script.parent.mkdir(parents=True)
        shutil.copyfile(FIXTURES / "adapter_cli.py", script)
        shim = bin_dir / (name + ".cmd")
        shim.write_text(
            '@echo off\nif "%~1"=="--version" (echo fixture 1.2.3) else (echo %ORCH_FIXTURE_LOGIN%)\n'
            '@exit /b 0\nSET "_prog=node"\n'
            f'"%_prog%" "%dp0%\\node_modules\\{name}\\fixture.py" %*\n',
            encoding="utf-8",
        )
        lookup = agents.executable
        monkeypatch.setattr(agents, "executable",
                            lambda exe: sys.executable if exe == "node.exe" else lookup(exe))
        prefix = [sys.executable, str(script)]
    else:
        shim = bin_dir / name
        shim.write_text(
            '#!/bin/sh\nif [ "$1" = "--version" ]; then echo "$ORCH_FIXTURE_PRODUCT 1.2.3"; exit 0; fi\n'
            'if [ -z "$ORCH_FIXTURE_CASE" ]; then echo "$ORCH_FIXTURE_LOGIN"; exit 0; fi\n'
            f'exec {shlex.quote(sys.executable)} -I {shlex.quote(str(FIXTURES / "adapter_cli.py"))} "$@"\n',
            encoding="utf-8",
        )
        shim.chmod(0o755)
        prefix = [str(shim)]
    monkeypatch.delenv("ORCH_FIXTURE_CASE", raising=False)
    if item.get("login"):
        monkeypatch.setenv("ORCH_FIXTURE_LOGIN", "not authenticated")
        assert agents._probe(item)["status"] == "needs login"
    monkeypatch.setenv("ORCH_FIXTURE_LOGIN", "authenticated")
    row = agents._probe(item)
    assert row["status"] == "detected", row
    assert Path(row["path"]) == shim
    assert row["version"] == (name + " 1.2.3" if item["version"] else None)
    monkeypatch.setattr(agents, "detect", lambda *args: [row])
    workspace = tmp_path / "isolated project"
    workspace.mkdir()
    monkeypatch.setattr(projects, "isolate", lambda root, run: {"cwd": str(workspace)})
    return item, prefix, workspace


def expected(item, workspace, log=None):
    """Independently expand each token once, without shell evaluation."""
    values = {"{prompt}": PROMPT, "{cwd}": str(workspace), "{model}": item.get("model")}
    tokens = shlex.split(item["template"])
    assert tokens[0] == item["detect"]
    args = [values.get(token, token) for token in tokens[1:]]
    if item["extract"] == "last-message":
        args[-1:-1] = ["--output-last-message", str(log.with_suffix(".answer"))]
    return args


def cli_task(worker, events, item, prefix, cwd, case):
    run = worker.create_run(item["id"], PROMPT, project=str(cwd))
    if item.get("register"):
        worker.store(dict(run, approvedRegistration=item["register"]))
    worker.dispatch()
    assert worker.run(run["id"])["status"] == "running"
    if item.get("register"):
        step = next(data for event, data in reversed(events) if event == "pty.start")
        assert step["argv"] == prefix + ["project", "add", str(cwd)]
        subprocess.run(step["argv"], cwd=cwd, input=b"continue\n", check=True, timeout=10,
                       env=dict(os.environ, ORCH_FIXTURE_CASE="registration"))
        worker.call("pty.exit", {"id": run["id"], "code": 0})
    spec = next(data for event, data in reversed(events) if event == "pty.start")
    assert spec["id"] == run["id"] and spec["cwd"] == str(cwd)
    log = Path(spec["log"])
    args = expected(item, cwd, log)
    assert spec["argv"] == prefix + args
    assert args.count(PROMPT) == 1
    env = dict(os.environ, ORCH_FIXTURE_CASE=case, ORCH_FIXTURE_FIELD=item.get("field", ""))
    with subprocess.Popen(spec["argv"], cwd=cwd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT, env=env) as child:
        try:
            line = child.stdout.readline()
            assert line and child.poll() is None, line
            log.write_bytes(line)
            assert worker.call("run.log", {"id": run["id"]}) == line.decode().strip()
            assert json.loads((cwd / "received.json").read_text()) == args
            if case == "stop":
                worker.call("run.stop", {"id": run["id"]})
                assert events[-1] == ("pty.stop", {"id": run["id"]})
                child.terminate()
            output, _ = child.communicate(None if case == "stop" else b"continue\n", timeout=10)
            with log.open("ab") as stream:
                stream.write(output)
        finally:
            if child.poll() is None:
                child.kill()
                child.wait(timeout=10)
    worker.call("pty.exit", {"id": run["id"], "code": child.returncode, "stopped": case == "stop"})
    report = worker.get_report(run["id"])
    assert report["agent"] == item["id"] and report["duration"] >= 0
    assert report["status"] == {"success": "succeeded", "fail": "failed", "stop": "stopped",
                                "missing": "failed"}[case]
    if case == "success":
        assert "Fixture answer" in report["summary"]
        if item["extract"] in ("last-message", "json-field"):
            assert report["summary"] == "Fixture answer"
    elif case == "fail":
        assert child.returncode == 17 and "Fixture provider refused" in report["summary"]
    elif case == "missing":
        assert child.returncode == 0 and "No final message" in report["summary"]
    else:
        assert child.returncode != 0 and "Fixture answer" not in report["summary"]


def acp_task(worker, events, inbox, item, prefix, cwd, case, monkeypatch):
    argv = agents.argv(item["template"], PROMPT, str(cwd), item.get("model", ""), protocol=True)
    args = expected(item, cwd)
    assert argv == prefix + args and PROMPT not in argv
    mode = {"success": "acp", "fail": "acp-refusal", "stop": "acp-stop"}[case]
    monkeypatch.setenv("ORCH_FIXTURE_CASE", mode)
    monkeypatch.setenv("ORCH_FIXTURE_PEER", str(FIXTURES / "protocol_peer.py"))
    run = worker.create_run(item["id"], PROMPT, project=str(cwd))
    worker.dispatch()
    assert worker.run(run["id"])["status"] == "running"
    # First output arrives before the completion callback. Windows and Linux
    # must both be able to interrupt the peer while its turn is still live.
    output = events.get(timeout=15)
    assert output["id"] == run["id"]
    assert output["text"] == ("working" if case == "stop" else "Read sample\n")
    if case == "stop":
        worker.call("run.stop", {"id": run["id"]})
        # The peer can still write before the main thread receives completion.
        assert worker.run(run["id"])["status"] == "running"
        assert run["id"] in worker.requests
    inbox.get(timeout=15)()
    assert json.loads((cwd / "received.json").read_text()) == args
    report = worker.get_report(run["id"])
    assert report["agent"] == item["id"] and report["duration"] >= 0
    assert report["status"] == {"success": "succeeded", "fail": "failed", "stop": "stopped"}[case]
    if case == "success":
        assert report["summary"] == "answer: " + PROMPT
        assert "private" not in worker.call("run.log", {"id": run["id"]})
    elif case == "fail":
        assert "refusal" in report["summary"]
    else:
        assert (cwd / "cancelled").exists()


def test_offline_adapter_contract(adapter, tmp_path, monkeypatch):
    item, prefix, cwd = adapter
    if item is USER_JSONL:
        folder = tmp_path / "state" / "adapters"
        folder.mkdir(parents=True)
        (folder / "custom.json").write_text(json.dumps(item), encoding="utf-8")
    events = []
    inbox = Queue()
    worker = Service(tmp_path / "state", lambda name, data: events.append((name, data)), inbox.put)
    try:
        worker.call("bootstrap", {})
        inbox.get(timeout=10)()
        assert worker.agent(item["id"])["status"] == "detected"
        assert worker.manifests[item["id"]] == (dict(item, status="untested") if item is USER_JSONL else item)
        if item["extract"] == "terminal-tail":
            # End with an authenticated connection for the task round trips below.
            for reply, connected in (("Reading project\nOK\n", True), ("OK\nlogin required", False),
                                     ("not OK", False), ("OK", True)):
                if item.get("register"):
                    with pytest.raises(ValueError, match="Confirm registration"):
                        worker.call("agent.test", {"id": item["id"]})
                run = worker.call("agent.test", {"id": item["id"], "approvedRegistration": item.get("register")})
                assert run["status"] == "running"
                if item.get("register"):
                    assert run["registering"]
                    worker.call("pty.exit", {"id": run["id"], "code": 0})
                worker.log(run).write_text(reply, encoding="utf-8")
                worker.call("pty.exit", {"id": run["id"], "code": 0})
                assert worker.agent(item["id"])["connected"] is connected
        for case in ("success", "fail", "stop"):
            if item["kind"] == "acp":
                output = Queue()
                worker.emit = lambda name, data: output.put(data) if name == "output" else None
                acp_task(worker, output, inbox, item, prefix, cwd, case, monkeypatch)
            else:
                assert item["kind"] in ("cli", "custom"), "Add a fixture for this transport"
                cli_task(worker, events, item, prefix, cwd, case)
        if item["extract"] == "json-field":
            cli_task(worker, events, item, prefix, cwd, "missing")
    finally:
        worker.db.close()
