"""A bounded planner. Only the main JSON-RPC thread can change workspace state."""
import json
import re
import threading
from concurrent.futures import Future
from pathlib import Path

from engine import planning

LOCAL = {"low", "balanced", "performance"}
TIERS = LOCAL | {"rules", "provider"}
CLI = {"codex", "claude", "grok"}
LIMITS = {"brainIdle": (10, 3600), "maxIterations": (1, 32),
          "maxPaidRuns": (0, 128), "maxGoalMinutes": (1, 1440)}


def can_conduct(agent):
    if not agent.get("connected") or agent.get("remoteAction"):
        return False
    if agent.get("type") == "api":
        return True
    from engine.agents import BUILTINS
    return (agent["id"] in CLI and agent["template"] == BUILTINS[agent["id"]]["template"]
            and not agent.get("env"))


def subscription(agent, prompt):
    """No workspace or agent command template is used as a planning environment."""
    import subprocess
    import tempfile
    from engine import agents, projects
    key = agent["id"]
    path = agents.locate(key)
    if not path or path != agent["path"] or not can_conduct(agent):
        raise ValueError("Retest the selected CLI")
    command = agents.launch_path(path)
    with tempfile.TemporaryDirectory(prefix="orchestrator-plan-") as cwd:
        if key == "grok":
            from engine.models import Cancellation
            from engine.protocols import execute
            return execute("acp", command + ["agent", "stdio"], cwd, prompt, {"timeout": 60},
                           Cancellation(), lambda _: None)
        answer = Path(cwd) / "answer.txt"
        if key == "codex":
            projects.git(Path(cwd), "init", "-q")
            command += ["exec", "--ephemeral", "--sandbox", "read-only", "--output-last-message", str(answer), "-"]
        elif key == "claude":
            command += ["-p", "--no-session-persistence", "--tools", "", "--disallowedTools", "mcp__*"]
        else:
            raise ValueError("Unknown subscription")
        with tempfile.TemporaryFile() as log:
            subprocess.run(command, cwd=cwd, input=prompt.encode(), stdout=log, stderr=subprocess.DEVNULL,
                           timeout=65, check=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            if key == "codex":
                if answer.is_symlink() or not answer.is_file() or answer.stat().st_size > 24000:
                    raise ValueError("Missing planner response")
                return answer.read_text(encoding="utf-8")
            log.seek(0)
            return log.read(24001).decode()


def stream_reply(emit):
    # Only human-readable conversational fields can stream. Never display
    # a task proposal or treat a partial JSON object as a command.
    buf = ""
    sent = 0

    def on_token(token):
        nonlocal buf, sent
        if len(buf) > 24000:
            return
        buf += token
        match = re.match(r'^\s*\{\s*"action"\s*:\s*"(?:reply|ask_user)"\s*,\s*"text"\s*:\s*"', buf)
        if not match:
            return
        try:
            value = json.JSONDecoder().raw_decode(buf[match.end()-1:] + '"')[0]
            value.encode("utf-8")
        except (ValueError, UnicodeError):
            return
        if len(value) > sent:
            emit("brain.token", {"text": value[sent:]})
            sent = len(value)
    return on_token


class Brain:
    def init_brain(self):
        from engine.localbrain import LocalBrain
        self.planning = False
        self._plan = None
        self.local = LocalBrain(self.root, self.brain_event)

    def brain_event(self, name, body):
        if name == "brain.state":
            download = body.get("download")
            active = body["awake"] or body["generating"] or (download and not download["done"])
            self.emit("brain.busy", {"active": bool(active)})
        self.emit(name, body)

    def brain_control(self, method, params):
        if method == "brain.forget":
            if params.get("confirmed") is not True or self.planning or self.requests or self.list_runs(active=True):
                raise ValueError("Finish active tasks and confirm clearing this conversation")
            self._plan = self._remote_review = None
            self.db.execute("DELETE FROM messages WHERE project=?", (self.settings()["project"],))
            self.emit("changed", {})
            return True
        if params.get("action") in ("delete", "runtime", "download") and params.get("confirmed") is not True:
            raise ValueError("Confirm the local model operation")
        return self.local.manage(params)

    def brain_context(self, path, catalog):
        return dict(connected={a["id"]: a.get("capabilities", ["chat"]) for a in catalog if a["connected"]},
                    project=Path(path).name, projects=[Path(p).name for p in self.get("projects", [])[:6]],
                    recent=[(r["agent"], r["id"], r["status"]) for r in self.list_runs() if r["project"] == path][:4],
                    reports=[(r["id"], r["agent"], r["status"], r["summary"][:120])
                             for r in self.summary_rows({"project": path, "limit": 3})],
                    conversation=[(m["role"], m["text"][:140]) for m in self.messages()[-4:]]
                    if path == self.settings()["project"] else [])

    def brainstorm(self, text, path, catalog, apply):
        config = self.settings()
        tier = config["brainTier"]
        if self.planning:
            raise ValueError("A planning request is already active")
        context = self.brain_context(path, catalog)
        prompt = planning.instruction(text, context)
        if len(prompt) > 9000:
            return apply(None)
        chosen = (next((a for a in catalog if a["id"] == config["conductor"]), None)
                  if tier == "provider" else None)
        if tier == "provider" and (not chosen or not can_conduct(chosen)):
            return apply(None)
        self.planning = True
        future = Future()

        def resolve(output, error=""):
            self.planning = False
            try:
                try:
                    action = planning.validate(output, context["connected"]) if not error else None
                except (ValueError, TypeError, RecursionError):
                    action = None
                if self.settings()["brainTier"] != tier:
                    action = None
                future.set_result(apply(action))
            except Exception as exc:
                future.set_exception(exc)

        if chosen and chosen["type"] == "api":
            try:
                self.request_model(chosen, prompt, resolve)
            except Exception:
                resolve("", "unavailable")
            return future

        def generate():
            try:
                output = (subscription(chosen, prompt) if chosen else
                          self.local.generate(tier, prompt, 70, stream_reply(self.emit), idle=config["brainIdle"]))
            except Exception:
                output = ""
            if self.post:
                self.post(lambda: resolve(output))
            else:
                resolve(output)
        if self.post:
            threading.Thread(target=generate, daemon=True, name="planner").start()
        else:
            generate()
        return future
