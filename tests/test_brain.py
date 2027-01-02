"""A real loopback wire for model contracts; no deployed providers or paid keys."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
from queue import Queue
import threading
from urllib.parse import urlsplit

import pytest

from engine import agents, planning, remote
from engine.brain import stream_reply
from engine.models import Cancellation
from engine.service import Service
from scripts.brain_eval import canned, examples, instruction, score, CONTEXT
from test_chat import repo


@pytest.fixture
def loopback():
    class Model(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            calls.append((self.path, body, self.headers.get("Authorization")))
            value = replies[body["messages"][0]["content"]] if replies else response[0]
            data = json.dumps({"choices": [{"message": {"role": "assistant", "content": value}}]}).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *args):
            pass

    calls, replies, response = [], {}, ["OK"]
    with ThreadingHTTPServer(("127.0.0.1", 0), Model) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            yield f"http://127.0.0.1:{server.server_port}", calls, replies, response
        finally:
            server.shutdown()


@pytest.mark.parametrize("key", ["groq", "lm-studio", "vllm", "llama-cpp", "mistral", "together"])
def test_real_loopback_for_openai_preset(key, loopback):
    base, calls, _, _ = loopback
    spec = agents.BUILTINS[key]
    suffix = urlsplit(spec["endpoint"]).path
    assert spec["capabilities"] == ["chat", "reports"]
    local = spec["auth"] == "none"
    agent = {"provider": spec["provider"], "model": base + suffix + " | text-only"}
    answer = remote.execute(agent, "ping", "" if local else "loopback-fixture", Cancellation(),
                            lambda _: None, {"id": "test", "test": True}, {})
    assert answer == "OK"
    assert calls == [(suffix + "/chat/completions",
                      {"model": "text-only", "messages": [{"role": "user", "content": "ping"}], "stream": False},
                      None if local else "Bearer loopback-fixture")]


def test_structured_routing_eval_over_loopback(loopback):
    base, calls, replies, _ = loopback
    replies.update({instruction(t, CONTEXT): canned(t, kind, ids) for t, kind, ids in examples()})
    agent = dict(provider="compatible-local", model=base + "/v1 | fixture")
    results = score(lambda prompt: remote.execute(agent, prompt, "", Cancellation(), lambda _: None, {}, {}))
    assert len(results) == len(calls) == 33
    assert all(row[-1] for row in results)


def test_brain_validates_loopback_decisions_before_launch(loopback, repo, tmp_path, monkeypatch):
    base, calls, _, response = loopback
    inbox, events = Queue(), []
    svc = Service(tmp_path / "state", lambda m, p: events.append((m, p)), inbox.put)
    project = svc.project_add(str(repo))["path"]
    svc.save_model(dict(name="Planner", provider="compatible-local", model=base + "/v1 | tiny"))
    svc.put("connected", {"planner": True, "codex": True, "claude": True})
    monkeypatch.setattr(agents, "argv", lambda *args: ["fake", "test"])
    svc.save({"brainSetup": True, "brainTier": "provider", "conductor": "planner"})
    request = {"prompt": "Please delegate this request", "project": project}

    def ask(output):
        response[0] = output
        future = svc.call("chat", request)
        inbox.get(timeout=10)()
        return future.result(timeout=5)

    for output in ("invalid json", '{"action":"shell","cmd":"push"}', '{"action":"reply","text":"ok","approved":true}',
                   '{"action":"route_task","agent":"invented","task":"x"}',
                   '{"action":"run_agents","agents":["codex","codex"],"task":"x"}'):
        assert ask(output)["kind"] == "pick"
        assert not svc.list_runs()
    reply = ask('{"action":"reply","text":"Can I help?"}')
    assert reply["text"] == "Can I help?"
    assert ask('{"action":"check_status"}')["kind"] == "summary"
    assert "don’t know" in ask('{"action":"summarise_reports"}')["text"]
    valid = '{"action":"split_task","tasks":{"codex":"review code","claude":"review documentation"}}'
    plan = ask(valid)
    assert plan["kind"] == "plan" and not svc.list_runs()
    with pytest.raises(ValueError):
        svc.chat(dict(request, prompt="different", planToken=plan["token"]))
    plan = ask(valid)
    svc.save({"maxPaidRuns": 4})
    with pytest.raises(ValueError):
        svc.chat(dict(request, planToken=plan["token"]))
    plan = ask(valid)
    approved = dict(request, planToken=plan["token"])
    result = svc.chat(approved)
    assert [r["task"] for r in result["runs"]] == ["review code", "review documentation"]
    assert [r["status"] for r in result["runs"]] == ["running", "queued"]
    with pytest.raises(ValueError):
        svc.chat(approved)
    assert len(calls) == 11


def test_local_fallback_no_provider_or_unapproved_action(tmp_path, repo, monkeypatch):
    svc = Service(tmp_path / "state", lambda *_: None)
    path = svc.project_add(str(repo))["path"]
    svc.put("connected", {"codex": True})
    svc.save({"brainTier": "low", "brainSetup": True})
    monkeypatch.setattr(svc.local, "generate", lambda *a, **k: (_ for _ in ()).throw(TimeoutError()))
    svc.local.error = "Model exited with code 42."
    reply = svc.chat({"project": path, "prompt": "Can you handle this?"}).result()
    assert reply["kind"] == "pick" and reply["error"] == svc.local.error
    assert svc.local.error in reply["text"] and "repair" in reply["text"]
    svc.local.error = "prompt: private message"
    reply = svc.chat({"project": path, "prompt": "Try again"}).result()
    assert "private message" not in str(reply) and "omitted" in reply["text"]
    assert not svc.list_runs()
    plan = svc.chat({"project": path, "prompt": "Goal: create hello.txt with exactly 'Hello'"})
    assert plan["kind"] == "plan" and "exact: hello.txt = Hello" in plan["text"]
    assert "What exact" in svc.chat({"project": path, "prompt": "Goal: fix it"})["text"]
    assert svc.messages()
    with pytest.raises(ValueError):
        svc.call("brain.forget", {})
    svc.call("brain.forget", {"confirmed": True})
    assert not svc.messages()
    with pytest.raises(ValueError):
        svc.call("brain.manage", {"action": "download", "tier": "low"})


def test_conversational_text_stream_excludes_action_fields():
    words = []
    for output in ('{"action":"route_task","text":"hidden"}', '{"action":"reply","text":"Hello\\nworld"}'):
        feed = stream_reply(lambda _, p: words.append(p["text"]))
        for part in output:
            feed(part)
    assert "".join(words) == "Hello\nworld"


def test_desktop_discovery_never_executes_a_version_on_first_launch(tmp_path, monkeypatch):
    pending, calls = Queue(), []
    svc = Service(tmp_path, lambda *_: None, pending.put)
    svc.fast_discovery = True
    monkeypatch.setattr(agents, "locate", lambda name: "/fake")
    monkeypatch.setattr(agents, "_check", lambda *args: calls.append(args) or (0, "ok"))
    svc.call("bootstrap", {})
    pending.get(timeout=5)()
    assert svc.agent("codex")["status"] == "detected" and not calls
    assert not svc.agent("codex")["connected"]


def test_distinct_assignments_verify_only_matching_user_checks(tmp_path, repo, monkeypatch):
    svc = Service(tmp_path / "state", lambda *_: None)
    path = svc.project_add(str(repo))["path"]
    svc.put("connected", {"codex": True, "claude": True})
    catalog = svc.catalog
    monkeypatch.setattr(svc, "catalog", lambda: [dict(a, editVerified=a["id"] in ("codex", "claude")) for a in catalog()])
    svc.save({"brainTier": "low"})
    monkeypatch.setattr(agents, "argv", lambda *args, **kw: ["fake"])
    request = {"project": path, "prompt": "Divide this work: create x.py and create y.py"}
    action = {"action": "split_task", "tasks": {"codex": "create x.py", "claude": "create z.py"}}
    monkeypatch.setattr(svc.local, "generate", lambda *args, **kw: json.dumps(action))
    assert "Which specific" in svc.chat(request).result()["text"]
    assert not svc.list_runs()
    action["tasks"]["claude"] = "create y.py"
    plan = svc.chat(request).result()
    assert "for @codex\nfile: x.py" in plan["text"] and "for @claude\nfile: y.py" in plan["text"]
    approved = svc.chat(dict(request, planToken=plan["token"]))
    assert [r["goal"]["criteria"] for r in approved["runs"]] == [["file: x.py"], ["file: y.py"]]


def test_absent_provider_falls_back_to_local_routing_and_reports(tmp_path, repo):
    svc = Service(tmp_path / "state", lambda *_: None)
    path = svc.project_add(str(repo))["path"]
    svc.put("settings", dict(svc.settings(), brainTier="provider", conductor="gone", brainSetup=True))
    assert svc.chat(dict(prompt="Can you help?", project=path))["kind"] == "pick"
    assert svc.summarize({"project": path}) == svc.summary({"project": path})


def test_provider_evaluation_supplies_independent_cancellation(monkeypatch):
    import runpy
    import sys
    from engine import brain

    tokens = []

    def scripted(agent, prompt, cancel):
        assert isinstance(cancel, Cancellation)
        tokens.append(cancel)
        return '{"action":"reply","text":"fixture"}'

    monkeypatch.setattr(agents, "locate", lambda _: sys.executable)
    monkeypatch.setattr(brain, "subscription", scripted)
    monkeypatch.setattr(sys, "argv", ["brain_eval.py", "--provider", "codex", "--approve-provider-requests"])
    runpy.run_path(str(Path(__file__).parents[1] / "scripts" / "brain_eval.py"), run_name="__main__")
    assert len(tokens) > 1 and len({id(token) for token in tokens}) == len(tokens)
