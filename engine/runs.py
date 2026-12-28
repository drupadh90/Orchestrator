"""Connection checks, bounded terminal reads and run persistence."""
import json
import re
import time
import uuid
from pathlib import Path

from engine import agents, projects
from engine.config import SENSITIVE

ANSI = re.compile(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\)|[@-Z\\-_])")
TEST = "Reply with exactly: OK"


def tail(path: Path):
    if not path.exists():
        return ""
    with path.open("rb") as stream:
        stream.seek(max(0, path.stat().st_size - 512 * 1024))
        text = stream.read(512 * 1024).decode("utf-8", "replace")
    return "\n".join(ANSI.sub("", text).splitlines()[-2000:])


def identifier(name):
    slug = re.sub("[^a-z0-9]+", "-", name.lower()).strip("-")
    if not slug or len(slug) > 40 or slug == "all":
        raise ValueError("Use a unique name with 1–40 Latin characters or numbers")
    return slug


def environment(env):
    if not isinstance(env, dict):
        raise ValueError("Environment must be an object")
    for key, value in env.items():
        if not re.fullmatch(r"[a-zA-Z_]\w*", key) or not isinstance(value, str) or "\0" in value:
            raise ValueError("Invalid environment variable")
        if SENSITIVE.search(value) or re.search("key|token|pass|secret|credential|authorization|^git_", key, re.I):
            raise ValueError("Set secrets in the agent's own login or inherited environment")
    return env


class Runs:
    def init_runs(self):
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS runs(
              id TEXT PRIMARY KEY, task_id TEXT, agent TEXT, status TEXT, data TEXT);
            CREATE INDEX IF NOT EXISTS by_status ON runs(status,agent);
            CREATE INDEX IF NOT EXISTS by_task ON runs(task_id);
        """)
        for row in self.list_runs(active=True):
            row.update(status="failed", error="Desktop session interrupted", finished=time.time())
            self.store(row)

    def agent(self, key):
        for row in self.catalog():
            if row["id"] == key:
                return row
        raise ValueError("Unknown agent")

    def save_agent(self, p):
        name = p["name"].strip()
        key = p.get("id") or identifier(name)
        if p.get("id"):
            old = self.agent(key)
            if key in self.manifests and key not in agents.CATALOG:
                raise ValueError("Edit this adapter in its JSON manifest and rescan")
            if old["type"] == "api":
                raise ValueError("Use the model editor for API agents")
            if old["type"] == "cli":
                name = old["name"]
        elif any(a["id"] == key for a in self.catalog()):
            raise ValueError("That agent name is already taken")
        if not name or len(name) > 80:
            raise ValueError("Agent name must contain 1–80 characters")
        env = environment(p.get("env", {}))
        template = p["template"].strip()
        if SENSITIVE.search(template) or SENSITIVE.search(name):
            raise ValueError("Remove credentials from the name and command. Use the CLI's sign-in.")
        if any(r["agent"] == key for r in self.list_runs(active=True)):
            raise ValueError("Finish or stop this agent's active runs before editing")
        if "{prompt}" not in template or len(template) > 4096:
            raise ValueError("Include {prompt} in a command up to 4096 characters")
        if "{model}" in template and not self.manifests.get(key, {}).get("model"):
            raise ValueError("Supply model in a manifest or use a literal model name")
        path = agents.resolve(template)
        record = dict(id=key, name=name, template=template, env=env)
        if key not in agents.CATALOG:
            record.update(type="custom", path=path, version=None, url="", error=None,
                          status="detected" if path else "not installed")
        self.put("agents", self.get("agents", {}) | {key: record})
        self.put("connected", self.get("connected", {}) | {key: False})
        self.emit("changed", {})
        return self.agent(key)

    def store(self, run):
        self.db.execute("INSERT INTO runs VALUES(?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET "
                        "status=excluded.status,data=excluded.data",
                        (run["id"], run["taskId"], run["agent"], run["status"], json.dumps(run, ensure_ascii=False)))

    def run(self, key):
        row = self.db.execute("SELECT data FROM runs WHERE id=?", (key,)).fetchone()
        if not row:
            raise ValueError("Unknown run")
        return json.loads(row[0])

    def list_runs(self, active=False):
        clause = ("WHERE status IN ('running','queued') ORDER BY rowid" if active
                  else "ORDER BY rowid DESC LIMIT 60")
        return [json.loads(r[0]) for r in self.db.execute("SELECT data FROM runs " + clause)]

    def log(self, run):
        return self.root / "logs" / (run["id"] + ".log")

    def create_run(self, key, task=TEST, project="", group=None, refs=None):
        agent = self.agent(key)
        rid = uuid.uuid4().hex[:12]
        run = dict(id=rid, agent=key, task=task, taskId=group or rid, project=project,
                   cwd="", branch="", started=None, finished=None, status="queued",
                   error="", test=not project, refs=refs or [])
        if agent.get("provider"):
            run["provider"] = agent["provider"]
            run["submissionOnly"] = agent["provider"] in {"grok-bot", "copilot-cloud", "jules"}
            run["disconnectOnly"] = run["submissionOnly"] or agent["provider"] == "chatgpt-dots"
        self.store(run)
        return run

    def launch(self, run):
        agent = self.agent(run["agent"])
        log = self.log(run)
        log.parent.mkdir(exist_ok=True)
        if run.get("install"):
            if run["command"] != agents.install_command(agents.BUILTINS[run["agent"]]):
                raise ValueError("Installation command changed. Confirm again.")
            folder = self.root / "checks" / run["id"]
            folder.mkdir(parents=True)
            return self.emit("pty.start", dict(id=run["id"], argv=run["command"], cwd=str(folder),
                                              env={}, log=str(log)))
        if run["test"] and agent["type"] == "api":
            return self.model_run(run, agent, TEST)
        if run["test"]:
            cwd = self.root / "checks" / run["id"]
            cwd.mkdir(parents=True)
            if agent["id"] == "codex":
                projects.git(cwd, "init", "-q", timeout=20)
            run["cwd"] = str(cwd)
        elif run.get("inPlace"):
            check = projects.info(run["project"])
            if check["error"] or check["git"] or check["path"] != run["project"]:
                raise ValueError("Project changed after confirmation. Review the folder again.")
            run["cwd"] = run["project"]
        elif run.get("goal") and run["cwd"]:
            self.goal_resume(run)
        else:
            run.update(projects.isolate(self.root, run))
        if agent.get("register"):
            if agent["register"] != run.get("approvedRegistration"):
                raise ValueError("Confirm project registration before running this agent")
            cmd = agents.argv(agent["register"], "register", run["cwd"], protocol=True)
            run["registering"] = True
            self.store(run)
            return self.emit("pty.start", dict(id=run["id"], argv=cmd, cwd=run["cwd"],
                env=agent["env"] | agents.launch_env(cmd), log=str(log.with_suffix(".register"))))
        self.store(run)
        return self.start_agent(run, agent)

    def start_agent(self, run, agent):
        log = self.log(run)
        prompt = run.get("goalPrompt", run["task"])
        if run["refs"]:
            prompt += "\n\nRead-only reference paths:\n" + "\n".join(run["refs"])
        if agent["type"] == "api":
            return self.model_run(run, agent, prompt)
        spec = self.manifests.get(agent["id"], {})
        protocol = spec.get("kind") in ("acp", "mcp")
        cmd = agents.argv(agent["template"], prompt, run["cwd"], spec.get("model", ""), protocol)
        cmd = self.goal_command(run, cmd)
        if protocol:
            return self.protocol_run(run, spec, cmd, prompt)
        if spec.get("extract") == "last-message" and agent["template"] == spec["template"]:
            cmd[-1:-1] = ["--output-last-message", str(log.with_suffix(".answer"))]
        self.emit("pty.start", dict(id=run["id"], argv=cmd, cwd=run["cwd"],
                                    env=agent["env"] | agents.launch_env(cmd), log=str(log)))

    def dispatch(self):
        active = self.list_runs(active=True)
        running = [r for r in active if r["status"] == "running"]
        limit = self.settings()
        for run in active:
            if run["status"] != "queued" or len(running) >= limit["concurrency"]:
                continue
            if sum(r["agent"] == run["agent"] for r in running) >= limit["perAgent"]:
                continue
            if run.get("inPlace") and any(r["project"] == run["project"] for r in running):
                continue
            if run.get("serialGroup") and any(r["taskId"] == run["taskId"] for r in running):
                continue
            if not self.goal_ready(run, running):
                continue
            run.update(status="running", started=run["started"] or time.time())
            self.store(run)
            try:
                self.launch(run)
                running.append(run)
            except Exception as exc:
                self.finish(run, dict(code=-1, error=str(exc)))
        self.emit("busy", {"active": bool(running) or any(r.get("goal", {}).get("phase") == "paused"
                                                         for r in self.list_runs(active=True))})
        self.emit("changed", {})

    def finish(self, run, result):
        self._project_cache.pop(run["project"], None)
        log = self.log(run)
        output = tail(log.with_suffix(".answer")) or tail(log)
        spec = self.manifests.get(run["agent"], {})
        if spec.get("extract") == "json-field" and not run.get("install"):
            final = ""
            for line in output.splitlines():
                try:
                    value = json.loads(line)
                    for part in spec["field"].split("."):
                        value = value[part]
                    if isinstance(value, str) and value.strip():
                        final = value.strip()
                except (ValueError, TypeError, KeyError, RecursionError):
                    continue
            if final:
                log.with_suffix(".answer").write_text(final, encoding="utf-8")
                output = final
            elif result.get("code") == 0:
                result = dict(code=1, error="No final message in JSONL output")
        code = result.get("code")
        status = "stopped" if result.get("stopped") else "succeeded" if code == 0 else "failed"
        error = result.get("error") or ""
        if status == "failed" and not error:
            error = output[-3000:] or f"Agent exited with code {code}"
        if status == "stopped" and run.get("disconnectOnly") and run.get("started"):
            error = "Disconnected locally. Check the provider. Remote cancellation is not available."
        if run.get("install"):
            self.put("catalogV2", {})
            self.scan_id = None
            self.discover()
        elif run["test"]:
            expected = "Suparagent thread access verified" if run.get("provider") == "suparagent" else "OK"
            if run.get("provider") == "grok-bot":
                expected = "Grok Bot accepted the test webhook. Check its chat for the outcome."
            reply = output.strip()
            if spec.get("extract") == "terminal-tail" and reply:
                # CLI progress and banners may precede the exact final reply.
                reply = reply.splitlines()[-1].strip()
            if status == "succeeded" and reply != expected:
                status = "failed"
                error = "Expected exactly OK. Received " + (output[-2000:] or "no output")
            self.put("connected", self.get("connected", {}) | {run["agent"]: status == "succeeded"})
            if status != "succeeded" and self.settings()["conductor"] == run["agent"]:
                self.save({"conductor": ""})
        run.update(status=status, finished=time.time(), error=error)
        self.store(run)
        self.record_report(run)
        self.goal_finished(run)
        if not run.get("goal") and not run["test"] and not run.get("install"):
            report = self.get_report(run["id"])
            excerpt = " ".join(report["summary"].split())[:460]
            self.message(run["project"], "assistant", f"@{run['agent']} [{run['id']}] · {status}\n{excerpt}", [run["id"]])
        if run["test"]:
            self.emit("test.result", dict(id=run["id"], agent=run["agent"], status=status))

    def control(self, method, p):
        if method == "agent.save":
            return self.save_agent(p)
        if method == "agent.test":
            if p["id"].startswith("!"):
                raise ValueError("Correct the invalid manifest and rescan")
            agent = self.agent(p["id"])
            if agent.get("provider") == "grok-bot" and p.get("confirmedWebhook") is not True:
                raise ValueError("Confirm sending a real Grok Bot webhook first")
            registration = agent.get("register")
            if registration and registration != p.get("approvedRegistration"):
                raise ValueError("Confirm registration of the test directory first")
            run = self.create_run(p["id"])
            if registration:
                run["approvedRegistration"] = registration
                self.store(run)
            self.dispatch()
            return self.run(run["id"])
        run = self.run(p["id"])
        if method == "run.log":
            return tail(self.log(run))
        if method == "run.stop":
            if self.goal_stop(run):
                return
            if run["id"] in self.requests:
                self.stop_model(run)
            elif run["status"] == "running":
                self.emit("pty.stop", {"id": run["id"]})
            elif run["status"] == "queued":
                self.finish(run, {"stopped": True})
                self.dispatch()
        if method == "pty.exit" and run["status"] == "running":
            if self.goal_checked(run, p):
                return
            if run.pop("registering", False):
                self.store(run)
                if p.get("code") == 0 and not p.get("stopped") and not p.get("error"):
                    try:
                        return self.start_agent(run, self.agent(run["agent"]))
                    except (OSError, ValueError, RuntimeError) as exc:
                        p = dict(code=1, error=str(exc))
                elif not p.get("stopped"):
                    detail = tail(self.log(run).with_suffix(".register"))[-1000:]
                    p = dict(code=1, error="Project registration failed. " + (p.get("error") or detail))
            self.finish(run, p)
            self.dispatch()
