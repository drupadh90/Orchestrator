"""Project selection, local conversations and explicit task routing."""
import json
import uuid
import time
import re
from pathlib import Path

from engine import projects, routing, planning
from engine.goals import choose_fallback, choose_worker, criteria_for


class Chat:
    def init_chat(self):
        self._project_cache = {}
        self._remote_review = None
        self.schema("""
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
        with self.atomic():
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
        from engine.config import SENSITIVE
        if SENSITIVE.search(text):
            raise ValueError("Remove credentials from the prompt. Use the connection settings for keys.")
        if not text or len(text) > 16000:
            raise ValueError("Enter a task up to 16,000 characters")
        path = p.get("project", "")
        if path and path not in self.get("projects", []):
            raise ValueError("Select a registered project")
        catalog = self.catalog()
        available = {a["id"]: a for a in catalog if a["connected"]}
        if p.get("planToken"):
            plan = self._plan
            if (not plan or plan["token"] != p["planToken"] or time.monotonic() > plan["expires"]
                    or (text, path, p.get("refs", [])) != (plan["text"], plan["path"], plan["raw_refs"])
                    or [str(Path(ref).resolve(strict=True)) for ref in plan["raw_refs"]] != plan["refs"]
                    or self.settings()["project"] != path or self.settings() != plan["settings"]
                    or any(available.get(k) != a for k, a in plan["bindings"].items())
                    or self.catalog_revision != plan["revision"] or projects.baseline(Path(path)) != plan["base"]):
                raise ValueError("The plan expired or its inputs changed. Send your request again.")
            return self._submit(plan, p.get("parallel") is True and len(plan["tasks"]) > 1)

        def answer(result):
            self.message(path, "user", text)
            self.message(path, "assistant", result)
            self.emit("changed", {})
            return dict(kind="summary", text=result)

        def summary(agent="", today=False, local=True):
            query = dict(project=path, agent=agent, today=today)
            if not self.summary_rows(query | {"limit": 1}):
                return answer("I don’t know. There are no matching reports in this workspace.")
            return answer(self.summary(query)) if local else self.summarize(query, answer)

        def plan(tasks, *, suggested=False, goal=False):
            return self._review(p, text, path, tasks, available, suggested, goal, answer)

        def interpret(action):
            if not action:
                return dict(kind="pick", agents=list(available),
                            text="The brain could not verify a route. Which agent should take this task?")
            kind = action["action"]
            if kind == "check_status":
                rows = [r for r in self.list_runs() if r["project"] == path and not r["test"]][:8]
                return answer("\n".join(f"@{r['agent']} [{r['id']}] {r['status']} · {r['task'][:96]}" for r in rows)
                              or "There are no runs in this project yet.")
            if kind == "summarise_reports":
                return summary(action.get("agent", ""), today=bool(re.search(r"\btoday\b", text, re.I)))
            if kind in {"reply", "ask_user"}:
                if planning.needs_evidence(text):
                    return summary()
                return answer(action["text"])
            return plan(planning.assignments(action), suggested=True, goal=True)

        explicit_goal = bool(re.match(r"^goal\s*:", text, re.I))
        query = re.sub(r"^goal\s*:\s*", "", text, flags=re.I) if explicit_goal else text
        # Explicitly addressed messages never pass through a configured planner.
        assigned = p.get("agent")
        target = routing.route(query, catalog)
        if target["kind"] == "summary":
            return summary(target["agent"], target["today"], local=False)
        if not assigned and target["kind"] == "pick":
            for match in re.finditer(routing.BOT_NAME, query, re.I):
                bot = routing.bot_id(match[0])
                if not any(a.get("provider") == bot for a in available.values()):
                    raise ValueError(f"{match[0]} has no connected bot route. See Agents and the support matrix.")
            recognized = (None if re.search(routing.BOT_NAME, query, re.I)
                          else planning.known_request(query, catalog))
            if recognized and not re.match(r"^(?:ask|tell)\s+", query, re.I):
                return interpret(recognized)
        key = assigned or target.get("agent")
        if not key and explicit_goal:
            key = choose_worker(query, catalog)
            if not key:
                return answer("Which connected file-editing agent should handle this goal?")
        if key:
            keys = list(available) if key == "all" else [key]
            return plan(dict.fromkeys(keys, target["task"].strip()), goal=explicit_goal)
        config = self.settings()
        if config["brainTier"] != "rules":
            # Preserve explicit review of suggestions from legacy Smart Mode workspaces.
            if config["conductor"] and not config["brainSetup"] and available:
                return self.propose(text, list(available))
            return self.brainstorm(text, path, catalog, interpret, p.get("session", ""))
        return interpret(None) if not available else dict(kind="pick", agents=list(available),
                                                        text="Which agent should handle this task?")

    def _review(self, p, text, path, tasks, available, suggested, goal, answer):
        if not path:
            raise ValueError("Select a project first")
        if not tasks or any(k not in available for k in tasks):
            raise ValueError("Connect and test the selected agent in Agents first")
        if any(not task or len(task) > 16000 for task in tasks.values()):
            raise ValueError("Enter a task after the agent name")
        refs = p.get("refs", [])
        if not isinstance(refs, list) or len(refs) > 40:
            raise ValueError("Attach up to 40 local references")
        from engine.config import SENSITIVE
        for item in refs:
            if not isinstance(item, str) or not Path(item).is_absolute() or Path(item).drive.startswith("\\\\"):
                raise ValueError("Use absolute local references")
            for candidate in (Path(item), Path(item).resolve()):
                if (SENSITIVE.search(str(candidate)) or any(
                        part.casefold() in {".ssh", ".aws", ".gnupg", ".azure", ".kube", ".git", ".npmrc",
                                            "id_rsa", "id_ed25519", "credentials.json", "auth.json"}
                        or part.casefold().startswith(".env") or part.lower().endswith((".pem", ".key", ".pfx"))
                        for part in candidate.parts)):
                    raise ValueError("Sensitive reference paths cannot be attached")
        refs = [str(Path(item).resolve(strict=True)) for item in refs]
        if sum(map(len, refs)) > 8000:
            raise ValueError("The combined reference paths are too long for a command")
        project = projects.info(path)
        if project["error"]:
            raise ValueError(project["error"])
        bindings = {key: available[key] for key in tasks}
        editors = [k for k, a in bindings.items() if a.get("editVerified") and "edit-files" in a.get("capabilities", [])]
        if text.casefold().startswith("goal:") and len(editors) != len(bindings):
            return answer("Goals require live file-edit verification for each worker. Check the Connect board.")
        if not project["git"]:
            if any(a.get("fileProposal") for a in bindings.values()):
                raise ValueError("Model file proposals require an isolated Git worktree")
            if suggested or goal:
                return answer("Choose a Git project to run a reviewed plan. In-place edits require a direct @agent request.")
            if p.get("confirmInPlace") is not True:
                return dict(kind="confirm", text=f"{path} is not a Git repository. Run here without isolation?")
            if len(tasks) > 1:
                raise ValueError("In-place tasks require a single agent. Use a Git repository to compare versions.")
        settings = self.settings()
        external = [(k, "persistent project", a["register"] + " before starting a thread")
                    if a.get("register") else (k, a["provider"], a["model"]) for k, a in bindings.items()
                    if a.get("remoteAction")]
        warning = ""
        if external:
            targets = "\n".join(f"@{k} ({provider}) {model}" for k, provider, model in external)
            warning = ("External actions may cost money and may continue after disconnecting.\n" + targets)
        # A model cannot choose a command to run or a file to read. Derive
        # verification exclusively from the user's own words and known project.
        checks = criteria_for(text, path) if editors and project["git"] and (
            goal or not any(a.get("remoteAction") for a in bindings.values())) else []
        per_editor = {key: checks for key in editors}
        if checks and len(set(tasks.values())) > 1:
            # Match only criteria the user requested. A generated assignment
            # cannot introduce a verification path or a command.
            per_editor = {key: [c for c in criteria_for(tasks[key], path) if c in checks]
                          for key in editors}
            if not all(per_editor.values()) or set(checks) != {c for group in per_editor.values() for c in group}:
                return answer("Which specific file or test should each coding agent be responsible for?")
        if not checks and editors and (text.casefold().startswith("goal:") or
                (goal and re.search(r"\b(build|create|write|fix|improve|implement|change|try|debug)\b", text, re.I))):
            return answer("What exact file or project test should I check to know when this is done? "
                          "Send the goal with that check, for example “Goal: fix the parser and run pytest”.")
        if not checks and settings["brainTier"] == "rules" and not suggested:
            goal = False
        base = projects.baseline(Path(path)) if project["git"] else {}
        plan = dict(path=path, text=text, tasks=tasks, refs=refs, bindings=bindings, base=base,
                    settings=settings, checks=per_editor, revision=self.catalog_revision)
        new_project = project["git"] and path not in self.get("reviewedProjects", [])
        if (p.get("voice") is True or suggested or len(tasks) > 1 or checks or goal or
                (new_project and (settings["brainSetup"] or settings["brainTier"] != "rules"))):
            token = uuid.uuid4().hex
            lines = [path, *[f"@{k} · {task}" for k, task in tasks.items()]]
            if refs:
                lines.append("References\n" + "\n".join(refs))
            if checks:
                for key, approved in per_editor.items():
                    lines.append(f"Acceptance checks for @{key}\n" + "\n".join(approved))
                fallback = None if external else choose_fallback(text, available, tasks)
                if fallback:
                    plan["fallback"] = fallback
                    bindings[fallback] = available[fallback]
                    lines.append(f"After two failures, @{fallback} may continue in the same checkout with "
                                 "the same task and references. This may use credits.")
                lines.append(f"Up to {settings['maxIterations']} iterations per goal including retries, "
                             f"{settings['maxPaidRuns']} paid attempts in total, {settings['maxGoalMinutes']} minutes.")
                if any(c.startswith(("test:", "build:")) for c in checks):
                    lines.append("Approve only trusted projects. The listed checks run project code on this computer.")
            if len(editors) < len(tasks):
                lines.append("Chat and report bots receive one message each.")
            if warning:
                lines.append(warning)
            if SENSITIVE.search("\n\n".join(lines)):
                raise ValueError("Cannot approve a plan containing sensitive details. Review the worker configuration.")
            self._plan = dict(plan, token=token, raw_refs=list(p.get("refs", [])), expires=time.monotonic() + 300)
            return dict(kind="plan", token=token, text="\n\n".join(lines), parallel=len(tasks) > 1)
        if external:
            if SENSITIVE.search(warning):
                raise ValueError("Check the worker configuration. External action details contain sensitive data.")
            ticket = self._remote_review
            identity = (path, tasks, refs, external)
            if not ticket or ticket != (p.get("remoteToken"), identity):
                token = uuid.uuid4().hex
                self._remote_review = token, identity
                return dict(kind="remote", token=token, text=warning)
        result = self._submit(plan, False)
        if external:
            self._remote_review = None
        return result

    def _submit(self, plan, parallel):
        group = uuid.uuid4().hex[:12]
        path, refs = plan["path"], plan["refs"]
        created = []
        self.db.execute("BEGIN")
        try:
            for key, task in plan["tasks"].items():
                run = self.create_run(key, task, path, group, refs)
                run.update(plan["base"])
                agent = plan["bindings"][key]
                if agent.get("register"):
                    run["approvedRegistration"] = agent["register"]
                run["inPlace"] = not bool(plan["base"])
                if plan["checks"].get(key):
                    self.attach_goal(run, plan["checks"][key], parallel,
                                     fallback=plan["bindings"].get(plan.get("fallback")))
                if len(plan["tasks"]) > 1 and not parallel:
                    run["serialGroup"] = True
                self.store(run)
                created.append(run["id"])
            self.message(path, "user", plan["text"] + ("\n" + "\n".join(refs) if refs else ""))
            reply = "Assigned to " + ", ".join("@" + k for k in plan["tasks"])
            self.message(path, "assistant", reply, created)
            if plan.get("token"):
                self.put("reviewedProjects", list(dict.fromkeys(self.get("reviewedProjects", []) + [path])))
            self.db.execute("COMMIT")
            if plan.get("token"):
                self._plan = None
        except Exception:
            self.db.execute("ROLLBACK")
            raise
        self.dispatch()
        return dict(kind="runs", text=reply, runs=[self.run(key) for key in created])
