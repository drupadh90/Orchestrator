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

    def catalog(self, refresh=False):
        found = self.get("catalog")
        if refresh or not found:
            found = agents.detect()
            self.put("catalog", found)
        rows = {a["id"]: a for a in found}
        for key, override in self.get("agents", {}).items():
            rows[key] = rows.get(key, {}) | override
        connected = self.get("connected", {})
        return [dict(row, env=row.get("env", {}), connected=connected.get(key, False))
                for key, row in rows.items()]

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
        self.agent(key)
        rid = uuid.uuid4().hex[:12]
        run = dict(id=rid, agent=key, task=task, taskId=group or rid, project=project,
                   cwd="", branch="", started=None, finished=None, status="queued",
                   error="", test=not project, refs=refs or [])
        self.store(run)
        return run

    def launch(self, run):
        agent = self.agent(run["agent"])
        log = self.log(run)
        log.parent.mkdir(exist_ok=True)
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
        else:
            run.update(projects.isolate(self.root, run))
        self.store(run)
        prompt = run["task"]
        if run["refs"]:
            prompt += "\n\nRead-only reference paths:\n" + "\n".join(run["refs"])
        if agent["type"] == "api":
            return self.model_run(run, agent, prompt)
        cmd = agents.argv(agent["template"], prompt, run["cwd"])
        if agent["template"] == agents.CATALOG["codex"][1]:
            cmd[-1:-1] = ["--output-last-message", str(log.with_suffix(".answer"))]
        self.emit("pty.start", dict(id=run["id"], argv=cmd, cwd=run["cwd"],
                                    env=agent["env"], log=str(log)))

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
            run.update(status="running", started=time.time())
            self.store(run)
            try:
                self.launch(run)
                running.append(run)
            except Exception as exc:
                self.finish(run, dict(code=-1, error=str(exc)))
        self.emit("busy", {"active": bool(running)})
        self.emit("changed", {})

    def finish(self, run, result):
        self._project_cache.pop(run["project"], None)
        log = self.log(run)
        output = tail(log.with_suffix(".answer")) or tail(log)
        code = result.get("code")
        status = "stopped" if result.get("stopped") else "succeeded" if code == 0 else "failed"
        error = result.get("error") or ""
        if status == "failed" and not error:
            error = output[-3000:] or f"Agent exited with code {code}"
        if run["test"]:
            if status == "succeeded" and output.strip() != "OK":
                status = "failed"
                error = "Expected exactly OK. Received " + (output[-2000:] or "no output")
            self.put("connected", self.get("connected", {}) | {run["agent"]: status == "succeeded"})
            if status != "succeeded" and self.settings()["conductor"] == run["agent"]:
                self.save({"conductor": ""})
        run.update(status=status, finished=time.time(), error=error)
        self.store(run)
        self.record_report(run)
        if run["test"]:
            self.emit("test.result", dict(id=run["id"], agent=run["agent"], status=status))

    def control(self, method, p):
        if method == "agent.save":
            return self.save_agent(p)
        if method == "agent.test":
            run = self.create_run(p["id"])
            self.dispatch()
            return self.run(run["id"])
        run = self.run(p["id"])
        if method == "run.log":
            return tail(self.log(run))
        if method == "run.stop":
            if run["id"] in self.requests:
                self.stop_model(run)
            elif run["status"] == "running":
                self.emit("pty.stop", {"id": run["id"]})
            elif run["status"] == "queued":
                self.finish(run, {"stopped": True})
                self.dispatch()
        if method == "pty.exit" and run["status"] == "running":
            self.finish(run, p)
            self.dispatch()
