"""Project selection, local conversations and explicit task routing."""
import json
import uuid
from pathlib import Path

from engine import projects, routing


class Chat:
    def init_chat(self):
        self._project_cache = {}
        self._remote_review = None
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS messages(
                project TEXT NOT NULL, role TEXT, body TEXT, run_ids TEXT);
            CREATE INDEX IF NOT EXISTS conversations ON messages(project);
        """)

    def project_add(self, path):
        folder = Path(path).resolve(strict=True)
        if not folder.is_dir():
            raise ValueError("Select a project directory")
        project = projects.info(str(folder))
        if project["error"]:
            raise ValueError(project["error"])
        paths = self.get("projects", [])
        if project["path"] not in paths:
            self.put("projects", paths + [project["path"]])
        self.save({"project": project["path"]})
        self._project_cache[project["path"]] = project
        self.emit("changed", {})
        return project

    def projects(self, refresh=False):
        if refresh:
            self._project_cache.clear()
        result = []
        for path in self.get("projects", []):
            try:
                if path not in self._project_cache:
                    self._project_cache[path] = projects.info(path)
                row = self._project_cache[path]
            except (ValueError, OSError, RuntimeError) as exc:
                row = dict(name=Path(path).name, path=path, git=False, dirty=False,
                           branch="", commits=[], error=str(exc))
            result.append(row)
        return result

    def messages(self):
        rows = self.db.execute("SELECT * FROM messages WHERE project=? ORDER BY rowid DESC LIMIT 60",
                               (self.settings()["project"],))
        return [dict(role=r["role"], text=r["body"], runs=json.loads(r["run_ids"]))
                for r in reversed(rows.fetchall())]

    def message(self, project, role, text, ids=()):
        self.db.execute("INSERT INTO messages VALUES(?,?,?,?)", (project, role, text, json.dumps(ids)))

    def chat(self, p):
        text = p["prompt"].strip()
        if not text or len(text) > 16000:
            raise ValueError("Enter a task up to 16,000 characters")
        path = p.get("project", "")
        if path and path not in self.get("projects", []):
            raise ValueError("Select a registered project")
        catalog = self.catalog()
        available = [a["id"] for a in catalog if a["connected"]]
        target = routing.route(text, catalog)
        if target["kind"] == "summary":
            def save_summary(result):
                self.message(path, "user", text)
                self.message(path, "assistant", result)
                self.emit("changed", {})
                return dict(kind="summary", text=result)
            return self.summarize({"project": path, "agent": target["agent"], "today": target["today"]}, save_summary)
        key = p.get("agent") or target.get("agent")
        if not key:
            if available and self.settings()["conductor"]:
                return self.propose(text, available)
            return dict(kind="pick", agents=available, text="Which agent should handle this task?")
        if not path:
            raise ValueError("Select a project first")
        keys = available if key == "all" else [key]
        if not keys or any(k not in available for k in keys):
            raise ValueError("Connect and test the selected agent in Agents first")
        task = target["task"].strip()
        if not task:
            raise ValueError("Enter a task after the agent name")
        refs = p.get("refs", [])
        if not isinstance(refs, list) or len(refs) > 40:
            raise ValueError("Attach up to 40 local references")
        refs = [str(Path(item).resolve(strict=True)) for item in refs]
        if sum(map(len, refs)) > 8000:
            raise ValueError("The combined reference paths are too long for a command")
        project = projects.info(path)
        if project["error"]:
            raise ValueError(project["error"])
        if not project["git"] and any(a.get("fileProposal") for a in catalog if a["id"] in keys):
            raise ValueError("Model file proposals require an isolated Git worktree")
        if not project["git"] and p.get("confirmInPlace") is not True:
            return dict(kind="confirm", text=f"{path} is not a Git repository. Agents will edit this folder directly. Changes cannot be separately reviewed or undone here. Run in place?")
        if not project["git"] and len(keys) > 1:
            raise ValueError("In-place tasks require a single agent. Use a Git repository to compare versions.")
        external = [(a["id"], "persistent project", a["register"] + " before starting a thread")
                    if a.get("register") else (a["id"], a["provider"], a["model"]) for a in catalog
                    if a["id"] in keys and a.get("remoteAction")]
        if external:
            ticket, self._remote_review = self._remote_review, None
            identity = (path, keys, task, refs, external)
            if not ticket or ticket != (p.get("remoteToken"), identity):
                token = uuid.uuid4().hex
                self._remote_review = token, identity
                targets = "\n".join(f"@{k} ({provider}) {model}" for k, provider, model in external)
                return dict(kind="remote", token=token, text=(
                    "Send this task and any attached paths to:\n" + targets
                    + "\n\nExternal services can act outside the local worktree and may incur charges. "
                    "Stop may only disconnect the client. Review any remote changes on the service."))
        group = uuid.uuid4().hex[:12]
        baseline = projects.baseline(Path(path)) if project["git"] else {}
        created = []
        self.db.execute("BEGIN")
        try:
            for key in keys:
                run = self.create_run(key, task, path, group, refs)
                run.update(baseline)
                if self.agent(key).get("register"):
                    run["approvedRegistration"] = self.agent(key)["register"]
                run["inPlace"] = not project["git"]
                self.store(run)
                created.append(run["id"])
            self.message(path, "user", text + ("\n" + "\n".join(refs) if refs else ""))
            reply = "Assigned to " + ", ".join("@" + k for k in keys)
            self.message(path, "assistant", reply, created)
            self.db.execute("COMMIT")
        except Exception:
            self.db.execute("ROLLBACK")
            raise
        self.dispatch()
        return dict(kind="runs", text=reply, runs=[self.run(key) for key in created])
