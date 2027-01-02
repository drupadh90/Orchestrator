"""Scripted coding turns and real temporary Git worktrees. Never invokes provider CLIs."""
from pathlib import Path
import subprocess
import sys

import pytest

from engine import agents, criteria, projects
from engine.goals import choose_worker, criteria_for
from engine.service import Service

TASK = "create hello.txt with exactly Hello Orchestrator"
EXACT = "exact: hello.txt = Hello Orchestrator"


@pytest.fixture
def goal(tmp_path, monkeypatch):
    project = tmp_path / "source"
    project.mkdir()
    projects.git(project, "init", "-b", "main")
    (project / ".gitignore").write_text("__pycache__/\n.pytest_cache/\n")
    (project / "test_hello.py").write_text(
        "from pathlib import Path\n"
        "def test_hello():\n"
        "    assert Path('hello.txt').read_bytes() == b'Hello Orchestrator'\n")
    projects.git(project, "add", ".")
    projects.git(project, "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                 "commit", "-m", "Seed", "--no-gpg-sign")
    events = []
    svc = Service(tmp_path / "app", lambda name, data: events.append((name, data)))
    path = svc.project_add(str(project))["path"]
    svc.put("connected", {"codex": True, "claude": True})
    catalog = svc.catalog
    monkeypatch.setattr(svc, "catalog", lambda: [dict(a, editVerified=a["id"] in ("codex", "claude")) for a in catalog()])
    # The fake follows the approved agent command contract and produces
    # distinctly wrong bytes, then the expected content on a chosen attempt.
    fake = tmp_path / "worker.py"
    fake.write_text(
        "from pathlib import Path\n"
        "import os, sys\n"
        "Path('hello.txt').write_bytes(os.environ['FIXTURE_RESULT'].encode('utf-8'))\n"
        "print('The agent claims success.')\n")
    monkeypatch.setattr(agents, "argv", lambda template, prompt, *args: [sys.executable, str(fake), *(["-p"] if template.startswith("claude ") else []), prompt])

    class Session:
        def start(self, task=TASK, workers=("codex",), parallel=False, **settings):
            svc.put("settings", svc.get("settings", {}) | settings)
            ids = []
            for agent in workers:
                run = svc.create_run(agent, task, path, group="example")
                run.update(projects.baseline(project))
                svc.attach_goal(run, criteria_for(task, project), parallel)
                svc.store(run)
                ids.append(run["id"])
            self.ids = ids
            svc.dispatch()
            return ids[0]

        def current(self, index=0):
            return svc.run(self.ids[index])

        def spec(self, index=0):
            return next(data for name, data in reversed(events)
                        if name == "pty.start" and data["id"] == self.ids[index])

        def turn(self, content, index=0, stopped=False):
            import os
            spec = self.spec(index)
            # Route process stdout to a new log, mirroring supervisor.rs.
            with Path(spec["log"]).open("xb") as out:
                done = subprocess.run(spec["argv"], cwd=spec["cwd"], stdout=out,
                                      stderr=subprocess.STDOUT, timeout=25, stdin=subprocess.DEVNULL,
                                      env=os.environ | spec["env"] | {"FIXTURE_RESULT": content})
            svc.call("pty.exit", {"id": spec["id"], "code": done.returncode, "stopped": stopped})
            return self.current(index)

    session = Session()
    session.svc, session.events, session.project = svc, events, project
    yield session
    svc.db.close()


def test_first_attempt_and_cost_report(goal):
    key = goal.start()
    assert "model_reasoning_effort=low" in goal.spec()["argv"]
    run = goal.turn("Hello Orchestrator")
    assert run["status"] == "succeeded" and run["goal"]["iteration"] == 1
    assert not (goal.project / "hello.txt").exists()
    assert goal.svc.diff(key)["canMerge"]
    report = goal.svc.get_report(key)
    assert report["files"] == ["hello.txt"]
    assert "PASS " + EXACT in report["summary"] and "mechanical" in report["summary"]
    assert run["goal"]["history"][0]["model"] and run["goal"]["history"][0]["effort"] == "low"


def test_third_turn_corrects_same_worktree_and_preserves_logs(goal):
    key = goal.start()
    cwd = goal.spec()["cwd"]
    first = goal.turn("first")
    assert first["status"] == "running", first["error"] + str(first["goal"])
    with pytest.raises(ValueError):
        goal.svc.diff(key)
    assert "model_reasoning_effort=high" in goal.spec()["argv"]
    assert "FAIL " + EXACT in goal.spec()["argv"][-1]
    assert goal.turn("second")["status"] == "running"
    assert goal.spec()["cwd"] == cwd
    run = goal.turn("Hello Orchestrator")
    assert run["status"] == "succeeded"
    assert [t["effort"] for t in run["goal"]["history"]] == ["low", "high", "high"]
    assert goal.svc.log(run).with_suffix(".1.log").is_file()
    assert goal.svc.log(run).with_suffix(".2.diff").is_file()
    assert len(goal.svc.inbox()) == 1


def start_with_fallback(goal, **settings):
    svc = goal.svc
    svc.put("settings", svc.get("settings", {}) | settings)
    request = dict(project=svc.settings()["project"], prompt="Goal: @codex " + TASK)
    plan = svc.chat(request)
    assert plan["kind"] == "plan" and "After two failures, @claude" in plan["text"]
    run, = svc.chat(dict(request, planToken=plan["token"]))["runs"]
    goal.ids = [run["id"]]
    return run


def test_repeated_failure_retries_with_approved_worker(goal):
    first = start_with_fallback(goal)
    assert first["agent"] == "codex"
    assert goal.turn("wrong")["agent"] == "codex"
    retry = goal.turn("wrong")
    assert retry["status"] == "running" and retry["agent"] == "claude"
    assert retry["cwd"] == first["cwd"] and retry["branch"] == first["branch"]
    assert goal.spec()["argv"][-4:-1] == ["--effort", "high", "-p"]
    assert "FAIL " + EXACT not in goal.spec()["argv"][-1]
    run = goal.turn("Hello Orchestrator")
    assert run["status"] == "succeeded" and run["goal"]["paidRuns"] == 3
    assert [entry["agent"] for entry in run["goal"]["history"]] == ["codex", "codex", "claude"]
    assert goal.svc.get_report(run["id"])["agent"] == "claude"
    assert goal.svc.diff(run["id"])["canMerge"]


@pytest.mark.parametrize("disconnect", [False, True])
def test_fallback_respects_budget_and_connection(goal, disconnect):
    start_with_fallback(goal, maxPaidRuns=3 if disconnect else 2)
    goal.turn("wrong")
    if disconnect:
        goal.svc.put("connected", {"codex": True})
    run = goal.turn("wrong")
    assert run["status"] == "failed" and run["agent"] == "codex"
    assert ("disconnected" if disconnect else "Paid run budget") in run["error"]
    assert run["goal"]["iteration"] == 2


def test_same_failure_after_escalation(goal):
    goal.start()
    goal.turn("wrong")
    run = goal.turn("wrong")
    assert run["status"] == "failed" and "No progress" in run["error"]
    assert run["goal"]["iteration"] == 2
    assert not goal.svc.list_runs(active=True)


@pytest.mark.parametrize("limit,reason", [
    ({"maxIterations": 1}, "Iteration limit"), ({"maxPaidRuns": 1}, "Paid run budget"),
])
def test_caps_and_unverified_claim(goal, limit, reason):
    key = goal.start(**limit)
    run = goal.turn("invalid")
    report = goal.svc.get_report(key)
    assert run["status"] == report["status"] == "failed"
    assert reason in report["summary"] and "FAIL " + EXACT in report["summary"]


def test_timeout_before_dispatch_and_no_spend(goal):
    goal.start(maxGoalMinutes=0)
    assert goal.current()["status"] == "stopped"
    assert "Wall-clock" in goal.current()["error"]
    assert not any(e == "pty.start" for e, _ in goal.events)


def test_approval_request_is_a_hard_stop(goal):
    key = goal.start()
    Path(goal.spec()["log"]).write_text("Approval required to modify files")
    goal.svc.call("pty.exit", {"id": key, "code": 0})
    assert goal.current()["status"] == "failed"
    assert "approval" in goal.current()["error"] and goal.current()["goal"]["iteration"] == 1


def test_user_stop_waits_for_exit_keeps_unmerged_worktree(goal):
    key = goal.start()
    cwd = Path(goal.spec()["cwd"])
    (cwd / "hello.txt").write_text("unfinished")
    goal.svc.call("run.stop", {"id": key})
    assert goal.events[-1] == ("pty.stop", {"id": key})
    assert goal.current()["status"] == "running"
    goal.svc.call("pty.exit", {"id": key, "code": 1, "stopped": True})
    assert goal.current()["status"] == "stopped"
    assert (cwd / "hello.txt").read_text() == "unfinished"
    assert "unfinished" in goal.svc.diff(key)["diff"]


def test_pause_and_resume_do_not_run_concurrently(goal):
    key = goal.start()
    cwd = goal.spec()["cwd"]
    goal.svc.call("goal.control", {"id": key, "action": "pause"})
    assert goal.events[-1] == ("pty.stop", {"id": key})
    goal.svc.call("pty.exit", {"id": key, "code": 1, "stopped": True})
    assert goal.current()["goal"]["phase"] == "paused"
    assert not goal.svc.inbox()
    goal.svc.call("goal.control", {"id": key, "action": "resume"})
    assert goal.spec()["cwd"] == cwd
    assert goal.turn("Hello Orchestrator")["status"] == "succeeded"


def test_approved_project_test_must_pass_independently(goal, monkeypatch):
    monkeypatch.setattr(criteria, "command", lambda _: [sys.executable, "-m", "pytest", "-q"])
    key = goal.start(task="create hello.txt and run pytest", maxIterations=1)
    assert goal.turn("bad")["goal"]["phase"] == "verifying"
    assert goal.current()["status"] == "running"
    with pytest.raises(ValueError):
        goal.svc.diff(key)
    assert goal.turn("")["status"] == "failed"
    report = goal.svc.get_report(key)
    assert "FAIL test:" in report["tests"] and "test_hello" in report["tests"]


def test_test_repair_includes_failure_then_requires_a_passing_rerun(goal, monkeypatch):
    # Deliberately misleading agent output. The result must come from our
    # independent checks on the same persistent checkout.
    checker = ("from pathlib import Path; import sys; "
               "good=Path('hello.txt').read_bytes()==b'Hello Orchestrator'; "
               "print('1 passed' if good else 'FAILED test_hello.py::test_bytes'); "
               "sys.exit(0 if good else 1)")
    monkeypatch.setattr(criteria, "command", lambda _: [sys.executable, "-c", checker])
    key = goal.start(task="create hello.txt and run pytest")
    assert goal.turn("bad")["goal"]["phase"] == "verifying"
    assert goal.turn("")["goal"]["phase"] == "working"
    assert "test_hello.py::test_bytes" in goal.spec()["argv"][-1]
    assert goal.turn("Hello Orchestrator")["goal"]["phase"] == "verifying"
    assert goal.turn("")["status"] == "succeeded"
    evidence = goal.svc.get_report(key)["tests"]
    assert "FAIL test:" in evidence and "PASS test:" in evidence


def test_stop_while_verifying_does_not_start_another_worker(goal, monkeypatch):
    monkeypatch.setattr(criteria, "command", lambda _: [sys.executable, "-m", "pytest"])
    key = goal.start(task="create hello.txt and run pytest")
    assert goal.turn("Hello Orchestrator")["goal"]["phase"] == "verifying"
    goal.svc.call("goal.control", {"id": key, "action": "stop"})
    assert goal.events[-1] == ("pty.stop", {"id": key})
    goal.svc.call("pty.exit", {"id": key, "code": 1, "stopped": True})
    assert goal.current()["status"] == "stopped"
    assert not goal.svc.list_runs(active=True)
    assert "FAIL test:" in goal.svc.get_report(key)["tests"]


def test_deadline_kills_running_worker_and_expires_queued_sibling(goal, monkeypatch):
    callbacks = []
    timers = []

    class Timer:
        daemon = False
        def __init__(self, delay, callback):
            self.callback = callback

        def start(self):
            timers.append(self)

        def cancel(self):
            pass

    monkeypatch.setattr("engine.goals.threading.Timer", Timer)
    goal.svc.post = callbacks.append
    key = goal.start(workers=("codex", "claude"))
    for rid in goal.ids:
        run = goal.svc.run(rid)
        run["goal"]["deadline"] = 0
        goal.svc.store(run)
    for timer in timers:
        timer.callback()
    for callback in callbacks:
        callback()
    assert ("pty.stop", {"id": key}) in goal.events
    assert goal.current(1)["status"] == "stopped"
    goal.svc.call("pty.exit", {"id": key, "code": 1, "stopped": True})
    assert all("Wall-clock" in goal.svc.get_report(k)["summary"] for k in goal.ids)
    assert not goal.svc.list_runs(active=True)


def test_budget_shared_across_agents(goal):
    goal.start(workers=("codex", "claude"), concurrency=2, parallel=True, maxPaidRuns=1)
    assert goal.current()["status"] == "running"
    assert goal.current(1)["status"] == "stopped"
    assert "Paid run budget" in goal.current(1)["error"]
    assert goal.turn("Hello Orchestrator")["status"] == "succeeded"
    assert goal.ids[0] in goal.svc.messages()[-1]["text"]


def test_sequential_even_with_spare_capacity_without_parallel_approval(goal):
    goal.start(workers=("codex", "claude"), concurrency=2, maxIterations=1)
    assert goal.current(1)["status"] == "queued"
    first = goal.turn("bad")
    assert goal.current(1)["status"] == "running"
    second = goal.turn("Hello Orchestrator", index=1)
    assert first["cwd"] != second["cwd"]
    assert "Review @claude first" in goal.svc.messages()[-1]["text"]


def test_chat_only_and_non_git_never_loop(goal):
    svc = goal.svc
    svc.put("connected", {"codex": True, "assistant": True})
    svc.put("agents", {"assistant": dict(id="assistant", type="custom", name="Assistant", status="detected",
                                         capabilities=["chat", "reports"])})
    for key in ("assistant", "codex"):
        run = svc.create_run(key, TASK, str(goal.project))
        run["inPlace"] = key == "codex"
        with pytest.raises(ValueError, match="coding agents"):
            svc.attach_goal(run, [EXACT])


@pytest.mark.parametrize("value", ["exact: ../hello.txt = world", "file: .git/config", "file: C:/keys",
                                    "test: python -c evil", "test: npm test && exit 0", "push: main"])
def test_reject_unapproved_checks(value):
    with pytest.raises(ValueError):
        criteria.validate([value])


@pytest.mark.parametrize("phrase", [
    "and do not run pytest", ", don't run npm test", " and don’t run the tests",
    ", never run cargo build", ", skip the build", " without running tests",
    ", do not run tests and then run the build", ", explain pytest",
    ", document \"install dependencies, then run npm test\"", ", describe the go test command",
    ", check pytest.ini", ", run no tests",
])
def test_no_host_command_for_negations_or_mentions(tmp_path, phrase):
    (tmp_path / "package.json").write_text("{}")
    assert criteria_for("@codex update foo.py " + phrase, tmp_path) == ["file: foo.py"]


@pytest.mark.parametrize("content", [
    "npm test", "run pytest", "run the tests", "cargo build", "run npm run build",
    '"create x.py and run pytest"', "“run go test and then run the build”",
])
def test_literal_file_contents_are_never_directives(tmp_path, content):
    (tmp_path / "package.json").write_text("{}")
    value = content.strip('"“”')
    assert criteria_for(f"create note.txt with exactly {content}", tmp_path) == [f"exact: note.txt = {value}"]


def test_positive_commands_outside_content_still_work(tmp_path):
    (tmp_path / "package.json").write_text("{}")
    assert criteria_for('create note.txt containing "run npm test" and run pytest', tmp_path) == [
        "exact: note.txt = run npm test", "test: python -m pytest -q"]
    assert criteria_for("Goal: @codex fix the failing tests, then run the build", tmp_path) == [
        "tracked changes", "test: npm test", "build: npm run build"]
    assert criteria_for("Have Codex run npm test", tmp_path) == ["test: npm test"]
    assert criteria_for("Change only bounds.py, run pytest and briefly explain your approach.", tmp_path) == [
        "tracked changes", "test: python -m pytest -q"]


def test_criteria_and_worker_choice(tmp_path):
    assert criteria_for(TASK, tmp_path) == [EXACT]
    assert criteria_for('create hello.txt containing "Hello Orchestrator" then report', tmp_path) == [EXACT]
    assert criteria_for("write hello.txt with exactly the ASCII text Hello Orchestrator (no trailing newline).",
                        tmp_path) == [EXACT]
    assert criteria_for("fix it", tmp_path) == []
    assert criteria_for("run tests", tmp_path) == []
    assert criteria_for("implement a fix and run cargo test", tmp_path) == ["tracked changes", "test: cargo test"]
    local = {"id": "local", "editVerified": True, "connected": True, "auth": "none", "capabilities": ["edit-files"]}
    chat = dict(local, id="chat", capabilities=["chat"])
    codex = agents.entry(agents.BUILTINS["codex"]) | {"connected": True, "editVerified": True}
    assert choose_worker("rename logo.png", [chat, codex, local]) == "local"
    assert choose_worker("debug a race", [chat, codex, local]) == "codex"
    assert choose_worker("debug a race", [chat]) is None
