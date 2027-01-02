"""Engine failure recovery and authorization boundaries without provider or CLI traffic."""
import json
from multiprocessing.connection import Pipe, answer_challenge, deliver_challenge
from pathlib import Path
from queue import Queue
import sqlite3
from threading import Lock
import time
from types import SimpleNamespace

import pytest

from engine import agents, brain, criteria, goals, main, managed, mcp_server, models, providers
from engine.service import Service

SECRET = "sk-EXAMPLE1234567890"


@pytest.fixture
def svc(tmp_path, monkeypatch):
    inbox = Queue()
    events = []
    service = Service(tmp_path / "home", lambda *event: events.append(event), inbox.put)
    monkeypatch.setattr(service, "discover", lambda *_: None)
    service.inbox_for_test = inbox
    service.events_for_test = events
    try:
        yield service
    finally:
        for timer in [*service._deadlines.values(), *service._timers().values()]:
            timer.cancel()
        service.local.close()
        service.db.close()


@pytest.fixture
def scheduler(monkeypatch):
    """Queue timer and thread callbacks until the test chooses to deliver them."""
    jobs = []
    timers = []

    class Timer:
        def __init__(self, delay, callback):
            self.delay, self.fire, self.cancelled = delay, callback, False

        def start(self):
            timers.append(self)

        def cancel(self):
            self.cancelled = True

    def thread(*, target, **_kwargs):
        return SimpleNamespace(start=lambda: jobs.append(target))

    for module in (models, goals, brain):
        monkeypatch.setattr(module, "threading", SimpleNamespace(Timer=Timer, Thread=thread, Lock=Lock))
    return SimpleNamespace(jobs=jobs, timers=timers)


def conductor(service):
    row = service.save_model(dict(name="Planner", model="offline", provider="openai"))
    service.put("connected", {row["id"]: True})
    service.save({"conductor": row["id"]})
    return service.agent(row["id"])


def test_bad_callback_and_broken_error_reply_cannot_stop_next_callback(monkeypatch, capsys):
    def broken(**_kwargs):
        raise ValueError(SECRET)
    successful = []
    main.posted(broken)
    monkeypatch.setattr(main, "send", broken)
    main.failure(7, RuntimeError(SECRET))
    main.posted(lambda: successful.append(True))
    assert successful == [True]
    captured = capsys.readouterr()
    assert "posted callback" in captured.err and "error reply" in captured.err
    assert "ValueError" in captured.err and SECRET not in (captured.err + captured.out)


def test_credential_reply_consumed_before_worker_starts(svc, scheduler, monkeypatch):
    generated, completed = [], []
    monkeypatch.setattr(providers, "generate", lambda *_: generated.append(True) or "done")
    request = svc.request_model(conductor(svc), "private", lambda *reply: completed.append(reply))
    assert not scheduler.jobs
    for key in ("first", "duplicate"):
        svc.call("credential.reply", {"request": request, "key": key})
    assert len(scheduler.jobs) == 1
    scheduler.jobs.pop()()
    svc.inbox_for_test.get_nowait()()
    svc.call("credential.reply", {"request": request, "key": "late"})
    assert generated == [True] and completed == [("done", "")]
    assert not scheduler.jobs and not svc.requests and scheduler.timers[0].cancelled


def test_vault_failure_is_terminal_and_never_sends_empty_key(svc, scheduler):
    completed = []
    request = svc.request_model(conductor(svc), "private", lambda *reply: completed.append(reply))
    svc.call("credential.reply", {"request": request, "error": "vault inaccessible"})
    svc.call("credential.reply", {"request": request, "key": "late"})
    assert "vault inaccessible" in completed[0][1]
    assert len(completed) == 1 and not scheduler.jobs and not svc.requests


def test_conduct_timeout_prevents_late_reply_from_starting_work(svc, scheduler):
    conductor(svc)
    future = svc.conduct("prompt", lambda _: "late", lambda reason: reason)
    timer, = scheduler.timers
    assert 0 < timer.delay < 180
    timer.fire()
    svc.inbox_for_test.get_nowait()()
    assert "timed out" in future.result(timeout=.1)
    svc.call("credential.reply", {"request": future.request, "key": "late"})
    assert not scheduler.jobs and not svc.requests and not svc._deadlines


def test_planner_deadline_clears_busy_and_late_completion_is_ignored(svc, scheduler, monkeypatch):
    svc.save({"brainTier": "low"})
    monkeypatch.setattr(svc.local, "generate", lambda *_a, **_k: '{"action":"reply","text":"late"}')
    calls = []
    future = svc.brainstorm("Help", "", [], lambda action: calls.append(action) or "fallback")
    assert svc.planning and not future.done()
    timer, = scheduler.timers
    assert 0 < timer.delay < 210
    timer.fire()
    svc.inbox_for_test.get_nowait()()
    assert future.result(timeout=.1) == "fallback" and not svc.planning
    scheduler.jobs.pop()()
    svc.inbox_for_test.get_nowait()()
    assert calls == [None] and timer.cancelled


def test_completion_is_idempotent_even_with_a_stale_copy(svc):
    run = svc.create_run("codex", task="Read the brief", project="example")
    run.update(status="running", started=time.time(), attempt="current")
    svc.store(run)
    stale = dict(run)
    svc.call("pty.exit", dict(id=run["id"], attempt="previous", code=1))
    assert svc.run(run["id"])["status"] == "running"
    svc.finish(run, {"code": 0})
    original = svc.get_report(run["id"])
    svc.finish(stale, {"code": 1, "error": "late completion"})
    assert svc.get_report(run["id"]) == original
    assert svc.run(run["id"])["status"] == "succeeded"
    assert svc.db.execute("SELECT count(*) FROM messages").fetchone()[0] == 1


def test_queued_retry_dispatches_after_completion_commit(svc, monkeypatch):
    run = svc.create_run("codex", task="Write a file", project="example")
    run.update(status="running", started=time.time(), goal={"phase": "working"})
    svc.store(run)
    dispatches = []

    def retry(row):
        svc._hold(row, "queued")

    def capture():
        dispatches.append((svc.db.in_transaction, svc.run(run["id"])["status"]))

    monkeypatch.setattr(svc, "goal_finished", retry)
    monkeypatch.setattr(svc, "dispatch", capture)
    svc.finish(run, {"code": 1})
    assert dispatches == [(False, "queued")]


def test_goal_timer_rearms_after_transient_error(svc, scheduler, monkeypatch):
    run = svc.create_run("codex", project="example")
    run["goal"] = {"phase": "working", "deadline": time.time() + 60}
    svc.store(run)
    svc._watch(run)

    def locked(_key):
        raise sqlite3.OperationalError("transient database error")

    with monkeypatch.context() as scoped:
        scoped.setattr(svc, "run", locked)
        scheduler.timers[0].fire()
        main.posted(svc.inbox_for_test.get_nowait())
    assert len(scheduler.timers) == 2
    run["goal"]["phase"] = "done"
    svc.store(run)
    scheduler.timers[1].fire()
    svc.inbox_for_test.get_nowait()()
    assert len(scheduler.timers) == 2 and not svc._timers()


def test_approval_detection_distinguishes_current_request_from_documentation():
    assert criteria.blocked("Approval required to modify files")
    assert criteria.blocked("Worker failed\nError: permission denied")
    assert not criteria.blocked('The docs say "approval required to modify files".')
    assert not criteria.blocked("No approval needed. All tests passed.")


@pytest.mark.parametrize("state", ["corrupt", "missing", "legacy", "absent-target"])
def test_inaccessible_pointer_warns_in_bootstrap(svc, state):
    pointer = svc.home / "location.json"
    if state in ("missing", "legacy"):
        pointer.unlink(missing_ok=True)
        if state == "missing":
            (svc.home / ".location-set").touch()
    else:
        pointer.write_text("{" if state == "corrupt" else json.dumps({"path": str(svc.home / "missing")}))
    other = Service(svc.home, lambda *_: None)
    try:
        other.discover = lambda *_: None
        data = other.call("bootstrap", {})
        assert data["warning"] and data["settings"]["dataDir"] == str(svc.home)
        assert not (svc.home / "missing").exists()
    finally:
        other.local.close()
        other.db.close()


def test_failed_pointer_replace_keeps_source_and_target_unchanged(svc, tmp_path, monkeypatch):
    source, target = tmp_path / "first", tmp_path / "second"
    source.mkdir()
    svc.call("settings.location", {"path": str(source)})
    saved = svc.db
    svc.put("sentinel", "source")
    other = Service(target, lambda *_: None)
    other.put("sentinel", "target")
    interrupted = other.create_run("codex", project="example")
    other.local.close()
    other.db.close()
    pointer = svc.home / "location.json"
    original = pointer.read_bytes()
    replace = Path.replace

    def denied(path, destination):
        if destination == pointer:
            raise PermissionError("pointer unavailable")
        return replace(path, destination)

    monkeypatch.setattr(Path, "replace", denied)
    with pytest.raises(PermissionError):
        svc.call("settings.location", {"path": str(target)})
    assert svc.root == source and svc.db is saved and svc.get("sentinel") == "source"
    assert pointer.read_bytes() == original and not list(svc.home.glob("location-*.tmp"))
    db = sqlite3.connect(target / "workspace.sqlite3")
    try:
        assert db.execute("SELECT value FROM prefs WHERE key='sentinel'").fetchone()[0] == '"target"'
        assert db.execute("SELECT status FROM runs WHERE id=?", (interrupted["id"],)).fetchone()[0] == "queued"
        assert db.execute("SELECT count(*) FROM reports").fetchone()[0] == 0
    finally:
        db.close()


def test_corrupt_legacy_runs_are_skipped_without_losing_other_work(svc):
    valid = svc.create_run("codex", task="preserve", project="example")
    svc.db.executemany("INSERT INTO runs VALUES(?,?,?,?,?)", [
        ("broken", "t", "codex", "running", "{"),
        ("partial", "t", "codex", "succeeded", '{"id":"partial"}'),
        ("list", "t", "codex", "queued", "[]"),
    ])
    svc.open_root(svc.root)
    data = svc.call("bootstrap", {})
    assert data["warning"] and [r["id"] for r in data["runs"]] == [valid["id"]]
    assert [r["id"] for r in svc.history({})["runs"]] == [valid["id"]]
    assert svc.get_report(valid["id"])["status"] == "failed"
    assert svc.db.execute("SELECT count(*) FROM runs").fetchone()[0] == 4


def test_atomic_save_and_database_limits(svc, monkeypatch):
    assert svc.db.execute("PRAGMA journal_mode").fetchone()[0].lower() == "wal"
    assert svc.db.execute("PRAGMA busy_timeout").fetchone()[0] >= 1000
    old = svc.get("agents")
    put = svc.put

    def fail(key, value):
        if key == "connected":
            raise sqlite3.OperationalError("write failed")
        put(key, value)

    monkeypatch.setattr(svc, "put", fail)
    with pytest.raises(sqlite3.OperationalError):
        svc.save_model(dict(name="Planner", provider="openai", model="offline"))
    assert svc.get("agents") == old and not svc.db.in_transaction


@pytest.mark.parametrize("params", [
    {"limit": True}, {"limit": "1"}, {"limit": 1.5}, {"today": 1}, {"agent": []}, {"project": 42},
])
def test_reject_invalid_summary_filters(svc, params):
    with pytest.raises(ValueError):
        svc.call("reports.summary", params)


def test_report_limit_and_pagination_are_applied_on_server(svc):
    row = svc.create_run("codex", task="summary", project="example")
    with svc.atomic():
        for n in range(304):
            row.update(id=f"row{n}", taskId=f"task{n}", status="succeeded", finished=time.time())
            svc.store(row)
            svc.record_report(row)
    assert not svc.summary_rows({"limit": -1})
    assert not svc.summary_rows({"limit": 0})
    assert len(svc.summary_rows({"limit": 10**80})) == 301
    first = svc.call("reports.page", {"filter": "Tasks"})
    second = svc.call("reports.page", {"filter": "Tasks", "offset": 40})
    assert len(first["reports"]) == len(second["reports"]) == 40 and first["more"]
    assert {r["id"] for r in first["reports"]}.isdisjoint(r["id"] for r in second["reports"])


def test_mcp_plan_does_not_steal_desktop_approval(svc, tmp_path, monkeypatch):
    path = str(tmp_path.resolve())
    svc.put("projects", [path])
    svc.save({"project": path, "brainSetup": True})
    svc.put("connected", {"codex": True})
    monkeypatch.setattr("engine.projects._check_root", lambda *_: True)
    monkeypatch.setattr("engine.projects.info", lambda *_: {"git": True, "error": ""})
    monkeypatch.setattr("engine.projects.baseline", lambda *_: {"base": "fixture"})
    bridge = mcp_server.Session(svc, path, "codex")
    monkeypatch.setattr(bridge, "available", lambda: {"codex": "Codex"})
    original = {"token": "desktop-only"}
    svc._plan = original
    response = bridge.call("run-task", {"agent": "codex", "task": "review the code"})
    assert response["kind"] == "plan" and response["status"] == "approval-required"
    assert "token" not in response and svc._plan is original
    assert not svc.list_runs() and not bridge.runs


def test_mcp_stalled_peer_does_not_block_second_handshake():
    # Local pipe pairs keep this independent of OS listener policy. One peer
    # stalls without authenticating while the other sends a complete request.
    slow, peer = Pipe()
    fast, other = Pipe()
    key = b"local-test"
    incoming = iter([slow, fast])

    class Listener:
        def __enter__(self):
            return self

        def accept(self):
            return next(incoming)

        def __exit__(self, kind, *_):
            return kind is StopIteration

    queue = Queue()
    session = SimpleNamespace(call=lambda method, args: method)
    with peer, other:
        mcp_server._serve(Listener(), session, queue.put, key)
        assert other.poll(3)
        answer_challenge(other, key)
        deliver_challenge(other, key)
        other.send_bytes(json.dumps(["list-agents", {}]).encode())
        queue.get(timeout=3)()
        assert other.poll(3)
        assert json.loads(other.recv_bytes()) == {"result": "list-agents"}


def test_sensitive_evidence_redacted_in_reports_digest_and_catalog(svc):
    row = svc.create_run("codex", task="test", project="example")
    path = svc.log(row)
    path.parent.mkdir(exist_ok=True)
    path.write_text(f"secret={SECRET}")
    svc.finish(row, {"code": 1, "error": f"token={SECRET}"})
    assert SECRET not in svc.db.execute("SELECT data FROM reports WHERE id=?", (row["id"],)).fetchone()[0]
    # Legacy reports can still contain sensitive evidence on disk.
    report = svc.get_report(row["id"])
    report["summary"] = SECRET
    svc.db.execute("UPDATE reports SET data=? WHERE id=?", (json.dumps(report), row["id"]))
    assert SECRET not in svc.call("reports.summary", {})
    assert SECRET not in json.dumps(svc.call("reports.page", {}))
    record = {"template": svc.agent("codex")["template"], "env": {"CI": "custom-value"}, "error": SECRET}
    svc.put("agents", {"codex": record})
    data = svc.call("bootstrap", {})
    assert all(a["env"] == {} for a in data["agents"])
    assert "custom-value" not in json.dumps(data["agents"])
    assert SECRET not in json.dumps(data["agents"] + data["reports"] + data["runs"])


@pytest.mark.parametrize("name", [".ssh/config", ".aws/config", ".env.local", "certificate.pem"])
def test_sensitive_reference_paths_rejected_before_launch(svc, name):
    path = svc.home / name
    path.parent.mkdir(exist_ok=True)
    path.write_text("fixture")
    with pytest.raises(ValueError, match="Sensitive reference"):
        svc._review({"refs": [str(path)]}, "read", str(svc.home), {"codex": "read"},
                    {"codex": {}}, False, False, lambda *_: None)
    assert not svc.list_runs()


@pytest.fixture
def path_codex(svc, monkeypatch, tmp_path):
    # Only the engine's events are recorded. No process is started.
    path = tmp_path / "codex.exe"
    path.write_bytes(b"fixture")
    monkeypatch.setattr(agents, "locate", lambda name: str(path) if name == "codex" else None)
    monkeypatch.setattr(agents, "_check", lambda *_: (0, "codex-cli 0.178.0"))
    monkeypatch.setattr("engine.projects.git", lambda *_a, **_k: "")
    row = agents.entry(svc.manifests["codex"]) | dict(path=str(path), status="detected")
    svc.put("catalogV2", dict(rows=[row], time=time.time(), revision=svc.catalog_revision))
    return path


def connect_path_codex(svc):
    run = svc.call("agent.test", {"id": "codex"})
    assert run["status"] == "running"
    svc.log(run).write_text("OK")
    svc.finish(run, {"code": 0})
    assert svc.agent("codex")["connected"]


def test_fast_path_refresh_cannot_erase_failed_identity_probe(svc, path_codex, monkeypatch):
    connect_path_codex(svc)
    monkeypatch.setattr(agents, "_check", lambda *_: (0, "Different product 1.2.3"))
    failed = agents._probe(svc.manifests["codex"])
    assert failed["status"] == "error"
    svc.put("catalogV2", dict(rows=[failed], failed=True, time=time.time() - 10, revision=svc.catalog_revision))
    svc.fast_discovery = True
    svc.post = None
    Service.discover(svc)
    row = svc.agent("codex")
    assert row["status"] == "error" and row["error"] == failed["error"]
    assert not row["connected"] and not row["editVerified"]


def test_first_connection_probes_product_before_sending_prompt(svc, path_codex, monkeypatch):
    monkeypatch.setattr(agents, "_check", lambda *_: (0, "Different product 1.2.3"))
    run = svc.call("agent.test", {"id": "codex"})
    assert run["status"] == "failed"
    assert not svc.agent("codex")["connected"]
    assert not any(name == "pty.start" for name, _ in svc.events_for_test)


def test_replaced_executable_revokes_connection_and_blocks_queued_task(svc, path_codex):
    connect_path_codex(svc)
    run = svc.create_run("codex", task="Review", project="example")
    path_codex.write_bytes(b"replacement")
    row = svc.agent("codex")
    assert not row["connected"] and not row["editVerified"]
    with pytest.raises(ValueError, match="changed|reconnect"):
        svc.launch(run)


def test_executable_rechecked_after_preparing_worktree(svc, path_codex, monkeypatch):
    connect_path_codex(svc)
    run = svc.create_run("codex", task="Review", project="example")

    def isolate(*_):
        path_codex.write_bytes(b"changed during isolation")
        return {"cwd": "fixture"}

    monkeypatch.setattr("engine.projects.isolate", isolate)
    svc.events_for_test.clear()
    with pytest.raises(ValueError, match="changed|reconnect"):
        svc.launch(run)
    assert not any(name == "pty.start" for name, _ in svc.events_for_test)


def test_managed_codex_cannot_inherit_path_connection(svc, path_codex):
    connect_path_codex(svc)
    queued = svc.create_run("codex", task="Edit", project="example")
    path = managed.path_for(svc.root)
    path.parent.mkdir(parents=True)
    path.write_bytes(b"managed fixture")
    (path.parent / managed.MARKER).write_text(managed.SHA256)
    row = svc.agent("codex")
    assert row["managed"] and row["status"] == "detected"
    assert not row["connected"] and not row["editVerified"]
    with pytest.raises(ValueError, match="connection check"):
        svc.launch(queued)


def test_missing_managed_codex_requires_new_path_check(svc, path_codex):
    svc.put("verifiedCodex", managed.TREE)
    svc.put("connected", {"codex": True})
    assert not svc.agent("codex")["connected"]
    with pytest.raises(ValueError, match="reconnect"):
        svc.launch(svc.create_run("codex", task="Edit", project="example"))
    connect_path_codex(svc)
    assert not svc.get("verifiedCodex")


def test_conductor_test_failure_during_planning_commits_and_ignores_late_plan(svc, scheduler):
    model = conductor(svc)
    future = svc.brainstorm("Help", "", [model], lambda action: action)
    assert svc.planning
    run = svc.create_run(model["id"])
    run.update(status="running", started=time.time())
    svc.store(run)
    svc.finish(run, {"code": 1, "error": "provider offline"})
    assert svc.run(run["id"])["status"] == svc.get_report(run["id"])["status"] == "failed"
    assert not svc.agent(model["id"])["connected"]
    assert svc.settings()["brainTier"] == "rules" and not svc.settings()["conductor"]
    svc.resolve_model(future.request, '{"action":"reply","text":"late"}', "")
    assert future.result(timeout=.1) is None and not svc.planning


def test_planner_redacts_current_prompt_and_history_before_truncation(svc, scheduler):
    model = conductor(svc)
    svc.message("", "user", "ordinary context")
    svc.message("", "user", "x" * 130 + " " + SECRET)
    future = svc.brainstorm(SECRET, "", [model], lambda action: action)
    prompt = svc.requests[future.request][1]
    assert "ordinary context" in prompt and prompt.count("[withheld]") >= 2
    assert SECRET[:8] not in prompt
    svc.resolve_model(future.request, "", "offline")


def test_chat_cancel_signals_cli_planner_and_discards_late_output(svc, path_codex, scheduler, monkeypatch):
    connect_path_codex(svc)
    svc.save({"conductor": "codex", "brainSetup": True})
    cancellations = []

    def subscription(_agent, _prompt, cancel):
        assert svc.call("chat.cancel", {"session": "planner"})
        cancellations.append(cancel.is_set())
        return '{"action":"reply","text":"late"}'

    monkeypatch.setattr(brain, "subscription", subscription)
    future = svc.call("chat", {"session": "planner", "prompt": "Hello"})
    scheduler.jobs.pop()()
    svc.inbox_for_test.get_nowait()()
    assert cancellations == [True] and not svc.planning and not svc.pending_chat
    with pytest.raises(ValueError, match="cancelled"):
        future.result(timeout=.1)
    assert not svc.messages() and not svc.call("chat.cancel", {"session": "planner"})


@pytest.mark.parametrize("change", ["sensitive", "oversized"])
def test_incomplete_diff_revokes_previous_approval(svc, monkeypatch, change):
    view = dict(diff="+safe", files=["file"], stat="1 file", token="original",
                canMerge=True, canDiscard=True, canPush=True)
    monkeypatch.setattr("engine.review.snapshot", lambda *_: dict(view))
    run = svc.create_run("codex", task="Edit", project="example")
    run.update(branch="fixture")
    svc.finish(run, {"code": 0})
    key = run["id"]
    assert svc.call("report.diff", {"id": key})["token"] == "original"
    view.update(token="new", diff=SECRET if change == "sensitive" else "x" * 240001)
    disabled = svc.call("report.diff", {"id": key})
    assert SECRET not in disabled["diff"] and not disabled["token"]
    assert not any(disabled[field] for field in ("canMerge", "canPush", "canKeep", "canDiscard"))
    assert not svc.db.execute("SELECT issued FROM reports WHERE id=?", (key,)).fetchone()[0]
    with pytest.raises(ValueError, match="Reopen"):
        svc.call("report.action", dict(id=key, action="discard", confirmed=True, token="original"))


def test_sensitive_generated_assignment_cannot_receive_plan_token(svc, monkeypatch):
    monkeypatch.setattr("engine.projects.info", lambda *_: {"git": True, "error": ""})
    monkeypatch.setattr("engine.projects.baseline", lambda *_: {"base": "fixture"})
    with pytest.raises(ValueError, match="sensitive"):
        svc._review({}, "Review", "example", {"codex": SECRET}, {"codex": {}}, True, False, lambda *_: None)
    assert svc._plan is None and not svc.list_runs()


def test_sensitive_remote_warning_cannot_receive_approval_token(svc, monkeypatch):
    monkeypatch.setattr("engine.projects.info", lambda *_: {"git": True, "error": ""})
    monkeypatch.setattr("engine.projects.baseline", lambda *_: {"base": "fixture"})
    available = {"bot": {"remoteAction": True, "provider": "fixture", "model": SECRET}}
    with pytest.raises(ValueError, match="sensitive"):
        svc._review({}, "Review", "example", {"bot": "Review"}, available, False, False, lambda *_: None)
    assert svc._remote_review is None and not svc.list_runs()


def test_submission_receipt_advises_checking_provider_before_retry(svc):
    run = svc.create_run("codex", task="Send", project="example")
    run["submissionOnly"] = True
    svc.finish(run, {"code": 0})
    summary = svc.call("reports.summary", {})
    assert "submitted" in summary and "check the provider" in summary.lower()
    assert "retry" not in summary.lower()


@pytest.mark.parametrize("raw", ["{", "null", "[]", '{"test":false,"disposition":"open"}'])
def test_corrupt_report_preserves_good_reports_and_run_history(svc, raw):
    good, bad = [svc.create_run("codex", task=name, project="example") for name in ("good", "bad")]
    for run in (good, bad):
        svc.finish(run, {"code": 0})
    svc.db.execute("UPDATE reports SET data=?, issued='stale' WHERE id=?", (raw, bad["id"]))
    boot = svc.call("bootstrap", {})
    assert [r["id"] for r in boot["reports"]] == [good["id"]]
    assert "Unreadable reports" in boot["warning"]
    assert {r["id"] for r in svc.history({})["runs"]} == {good["id"], bad["id"]}
    for only in (False, True):
        assert [r["id"] for r in svc.history({}, reports_only=only)["reports"]] == [good["id"]]
    assert [r["id"] for r in svc.summary_rows({})] == [good["id"]]
    with pytest.raises(ValueError, match="unreadable"):
        svc.diff(bad["id"])
    row = svc.db.execute("SELECT data, issued FROM reports WHERE id=?", (bad["id"],)).fetchone()
    assert tuple(row) == (raw, "")


def test_codex_update_identifies_pinned_reinstall(tmp_path, monkeypatch):
    monkeypatch.setattr(managed, "plan", lambda *args: None)
    monkeypatch.setattr(managed, "_replace", lambda *args: "")
    monkeypatch.setattr(managed, "check_managed", lambda *args: None)
    message = managed.perform(tmp_path, "update")["message"]
    assert f"Reinstalled pinned Codex {managed.VERSION}" in message
