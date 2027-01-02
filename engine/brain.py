"""A bounded planner. Only the main JSON-RPC thread can change workspace state."""
import json
import re
import threading
from concurrent.futures import Future
from pathlib import Path

from engine import planning
from engine.config import scrub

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


def subscription(agent, prompt, cancel):
    """No workspace or agent command template is used as a planning environment."""
    import subprocess
    import tempfile
    from engine import agents, projects
    key = agent["id"]
    if agent.get("managed"):
        from engine.managed import check_managed
        path = check_managed(Path(agent["path"]), key)
    else:
        path = agents.locate(key)
    if not path or path != agent["path"] or not can_conduct(agent):
        raise ValueError("Retest the selected CLI")
    command = agents.launch_path(path)
    with tempfile.TemporaryDirectory(prefix="orchestrator-plan-") as cwd:
        if key == "grok":
            from engine.protocols import execute
            return execute("acp", command + ["agent", "stdio"], cwd, prompt, {"timeout": 60},
                           cancel, lambda _: None)
        answer = Path(cwd) / "answer.txt"
        if key == "codex":
            projects.git(Path(cwd), "init", "-q")
            command += ["exec", "--ephemeral", "--sandbox", "read-only", "--output-last-message", str(answer), "-"]
        elif key == "claude":
            command += ["-p", "--no-session-persistence", "--tools", "", "--disallowedTools", "mcp__*"]
        else:
            raise ValueError("Unknown subscription")
        import os
        import time
        from engine.protocols import _windows_job
        with tempfile.TemporaryFile() as log, tempfile.TemporaryFile() as source:
            source.write(prompt.encode())
            source.seek(0)
            deadline = time.monotonic() + 65
            if cancel.is_set():
                raise ValueError("Planner cancelled")
            with subprocess.Popen(command, cwd=cwd, stdin=source, stdout=log, stderr=subprocess.DEVNULL,
                                  env=agents.cli_environment(tool=key), start_new_session=os.name != "nt",
                                  creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)) as proc:
                job = None
                try:
                    if os.name == "nt":
                        job = _windows_job(proc)
                    while proc.poll() is None:
                        if cancel.wait(.1) or time.monotonic() >= deadline:
                            raise TimeoutError("Planner stopped")
                    if proc.returncode:
                        raise ValueError("CLI planner failed")
                finally:
                    if job:
                        job()
                    if proc.poll() is None:
                        projects._terminate(proc)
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
        self.pending_chat = {}
        self._plan = None
        self.local = LocalBrain(self.root, self.brain_event)

    def brain_event(self, name, body):
        if name == "brain.state":
            download = body.get("download")
            active = body.get("verifying") or body["awake"] or body["generating"] or (download and not download["done"])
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
        if params.get("action") in ("delete", "runtime", "download", "cancel") and params.get("confirmed") is not True:
            raise ValueError("Confirm the local model operation")
        return self.local.manage(params)

    def brain_context(self, path, catalog):
        return dict(connected={a["id"]: a.get("capabilities", ["chat"]) for a in catalog if a["connected"]},
                    project=Path(path).name, projects=[Path(p).name for p in self.get("projects", [])[:6]],
                    recent=[(r["agent"], r["id"], r["status"]) for r in self.list_runs() if r["project"] == path][:4],
                    reports=[(r["id"], r["agent"], r["status"], r["summary"][:120])
                             for r in self.summary_rows({"project": path, "limit": 3})],
                    conversation=[(m["role"], scrub(m["text"])[:140]) for m in self.messages()[-4:]]
                    if path == self.settings()["project"] else [])

    def brainstorm(self, text, path, catalog, apply, session=""):
        config = self.settings()
        tier = config["brainTier"]
        if self.planning:
            raise ValueError("A planning request is already active")
        context = self.brain_context(path, catalog)
        prompt = planning.instruction(scrub(text), context)
        if len(prompt) > 9000:
            return apply(None)
        chosen = (next((a for a in catalog if a["id"] == config["conductor"]), None)
                  if tier == "provider" else None)
        if tier == "provider" and (not chosen or not can_conduct(chosen)):
            return apply(None)
        self.planning = True
        future = Future()

        def resolve(output, error=""):
            if future.done():
                return
            self.planning = False
            try:
                try:
                    action = planning.validate(output, context["connected"]) if not error else None
                except (ValueError, TypeError, RecursionError):
                    action = None
                if self.settings()["brainTier"] != tier:
                    action = None
                result = apply(action)
                if error and isinstance(result, dict) and result.get("kind") == "pick":
                    from engine.localbrain import _safe_error
                    reason = _safe_error(error)
                    recovery = ("Open Brain settings to download or repair the model."
                                if tier in LOCAL else "Check your planner connection in Agents.")
                    result = dict(result, error=reason,
                                  text=f"Planning failed. {reason} {recovery} You can also choose a worker below.")
                future.set_result(result)
            except Exception as exc:
                future.set_exception(exc)

        def expire():
            if future.done():
                return
            try:
                if hasattr(future, "cli_cancel"):
                    future.cli_cancel.set()
                elif not chosen:
                    self.local.unload()
            finally:
                resolve("", "Planner deadline exceeded")

        if self.post:
            timer = threading.Timer(170 if not chosen else 75, lambda: self.post(expire))
            timer.daemon = True
            future.add_done_callback(lambda _: timer.cancel())
            timer.start()
        future.is_planner = True
        if chosen and chosen["type"] == "api":
            try:
                future.request = self.request_model(chosen, prompt, resolve)
            except Exception:
                resolve("", "unavailable")
            return future

        if chosen:
            from engine.models import Cancellation
            future.cli_cancel = Cancellation()

        def generate():
            error = ""
            try:
                output = (subscription(chosen, prompt, future.cli_cancel) if chosen else
                          self.local.generate(tier, prompt, 70, stream_reply(
                              lambda event, body: None if future.done() else self.emit(event, dict(body, session=session))),
                                              idle=config["brainIdle"]))
            except Exception as exc:
                output = ""
                # LocalBrain records the server's exit code and redacted stderr
                # before raising. Keep that detail in this turn's fallback.
                error = (self.local.error if not chosen else "") or exc
            if self.post:
                self.post(lambda: resolve(output, error))
            else:
                resolve(output, error)
        if self.post:
            try:
                threading.Thread(target=generate, daemon=True, name="planner").start()
            except RuntimeError:
                resolve("", "Planner thread unavailable")
        else:
            generate()
        return future
