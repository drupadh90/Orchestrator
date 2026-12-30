"""SQLite-backed application state. Only the worker opens this database."""
import json
from contextlib import contextmanager
import sqlite3
from pathlib import Path

from engine.discovery import Discovery
from engine.goals import Goals
from engine.brain import Brain, LIMITS, TIERS, can_conduct
from engine.runs import Runs
from engine.chat import Chat
from engine.reports import Reports
from engine.models import Models
from engine.config import Config, data_root, scrub
from concurrent.futures import Future


class Service(Brain, Goals, Discovery, Runs, Chat, Reports, Models, Config):
    def __init__(self, root: Path, emit, post=None):
        self.emit = emit
        self.post = post
        self.home = root.resolve()
        self.home.mkdir(parents=True, exist_ok=True)
        self.warning = ""
        self.open_root(data_root(self.home, self.warn))

    def warn(self, text):
        if text not in self.warning:
            self.warning = (self.warning + " " + text).strip()

    def schema(self, sql):
        # executescript implicitly commits a pending SQLite transaction.
        for statement in sql.split(";"):
            if statement.strip():
                self.db.execute(statement)

    @contextmanager
    def atomic(self):
        outer = not self.db.in_transaction
        if outer:
            self.db.execute("BEGIN IMMEDIATE")
        try:
            yield
            if outer:
                self.db.commit()
        except BaseException:
            if outer:
                self.db.rollback()
            raise

    def open_root(self, root: Path, pending=None, pointer=None):
        previous = vars(self).copy()
        root.mkdir(parents=True, exist_ok=True)
        database = root / "workspace.sqlite3"
        fresh = not database.exists()
        original = pointer.read_bytes() if pointer and pointer.exists() else None
        replaced = False
        db = sqlite3.connect(database, isolation_level=None, timeout=5)
        try:
            self.db, self.root, self.warning = db, root, ""
            self.init_models()
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA busy_timeout=5000")
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("PRAGMA journal_mode=WAL")
            with self.atomic():
                db.execute("CREATE TABLE IF NOT EXISTS prefs(key TEXT PRIMARY KEY,value TEXT NOT NULL)")
                self.load_adapters()
                self.init_runs()
                self.init_chat()
                self.init_reports()
                self.init_brain()
                self.put("workspaceFormat", 1)
                if pending:
                    self.settings()
                    pending.replace(pointer)
                    replaced = True
        except Exception:
            db.close()
            vars(self).clear()
            vars(self).update(previous)
            if fresh:
                database.unlink(missing_ok=True)
            if replaced:
                if original is None:
                    pointer.unlink(missing_ok=True)
                else:
                    pending.write_bytes(original)
                    pending.replace(pointer)
            raise
        if previous.get("warning") and not pending:
            self.warn(previous["warning"])
        if "db" in previous:
            previous["local"].close()
            previous["db"].close()

    def get(self, key, fallback=None):
        row = self.db.execute("SELECT value FROM prefs WHERE key=?", (key,)).fetchone()
        return json.loads(row[0]) if row else fallback

    def put(self, key, value):
        self.db.execute("INSERT OR REPLACE INTO prefs VALUES(?, ?)", (key, json.dumps(value)))

    def settings(self):
        stored = self.get("settings", {})
        defaults = dict(concurrency=1, perAgent=1, theme="dark", conductor="", project="",
                        brainTier="provider" if stored.get("conductor") else "rules", brainSetup=False,
                        brainIdle=60, maxIterations=8, maxPaidRuns=8, maxGoalMinutes=60)
        return defaults | stored | {"dataDir": str(self.root)}

    def save(self, changes):
        changes = dict(changes)
        if "brainTier" in changes and changes["brainTier"] != "provider":
            changes["conductor"] = ""
        elif "conductor" in changes and "brainTier" not in changes:
            changes["brainTier"] = "provider" if changes["conductor"] else "rules"
        for key, value in changes.items():
            if key in ("concurrency", "perAgent"):
                if type(value) is not int or not 1 <= value <= 16:
                    raise ValueError("Choose a limit from 1 to 16")
            elif key == "project" and value in self.get("projects", []):
                self._project_cache.pop(value, None)
                continue
            elif key == "conductor":
                if not isinstance(value, str) or (value and not can_conduct(self.agent(value))):
                    raise ValueError("Connect a chat model or a supported subscription CLI first")
            elif key == "brainTier" and isinstance(value, str) and value in TIERS:
                continue
            elif key == "brainSetup" and type(value) is bool:
                continue
            elif key in LIMITS:
                lo, hi = LIMITS[key]
                if type(value) is not int or not lo <= value <= hi:
                    raise ValueError(f"{key} must be between {lo} and {hi}")
            elif key != "theme" or value not in ("dark", "light"):
                raise ValueError(f"Invalid setting {key}")
        next_settings = self.settings() | changes
        if next_settings["brainTier"] == "provider" and not next_settings["conductor"]:
            raise ValueError("Choose a connected provider first")
        if any(k in changes for k in ("brainTier", "brainIdle", "conductor")):
            if self.planning:
                raise ValueError("Finish the current planning request before changing models")
            self.local.unload()
            self._plan = None
        self.put("settings", self.get("settings", {}) | changes)
        return self.settings()

    def call(self, method, params):
        if method == "hello":
            return {"protocol": 1}
        if method in ("brain.manage", "brain.forget"):
            return self.brain_control(method, params)
        if method in ("config.import", "settings.location"):
            dl = self.local.status()["download"]
            if self.planning or (dl and not dl["done"]):
                raise ValueError("Finish the current brain request or download first")
        if method in ("config.export", "config.import", "settings.location"):
            return self.configure(method, params)
        if method == "prepare":
            # Prewarm SQLite and manifests alongside WebView2. Do not start subprocesses yet.
            return True
        if method == "bootstrap":
            self.discover(params.get("rescan"))
            today = self.db.execute("""SELECT count(*) FROM runs WHERE id NOT IN invalid_runs
                AND json_extract(data,'$.test')=0 AND date(json_extract(data,'$.started'),'unixepoch','localtime')
                =date('now','localtime')""").fetchone()[0]
            return dict(today=today, warning=self.warning, settings=self.settings(), agents=scrub(self.catalog()), brain=self.local.status(),
                        projects=self.projects(params.get("rescan")), messages=self.messages(),
                        runs=scrub(self.list_runs()), reports=self.inbox())
        if method in ("agent.plan", "agent.install"):
            return self.installation(method, params)
        if method == "goal.control":
            return self.goal_control(params)
        if method == "reports.page":
            return self.history(params, reports_only=True)
        if method == "history":
            return self.history(params)
        if method == "reports.summary":
            return self.summarize(params)
        if method == "credential.reply":
            return self.authorize(params)
        if method == "agent.save" and params.get("type") == "api":
            return scrub(self.save_model(params))
        if method == "report.diff":
            return self.diff(params["id"])
        if method == "report.action":
            return self.action(params)
        if method == "voice.control":
            from engine.voice import voice_control
            return voice_control(self, params)
        if method == "chat.cancel":
            pending = self.pending_chat.pop(params.get("session"), None)
            if pending is None or pending.done():
                return False
            item = self.forget_request(getattr(pending, "request", ""))
            if getattr(pending, "is_planner", False):
                self.planning = False
            pending.set_exception(ValueError("Chat request cancelled"))
            if item:
                item[3].set()
            elif hasattr(pending, "cli_cancel"):
                pending.cli_cancel.set()
            elif getattr(pending, "is_planner", False):
                self.local.unload()
            return True
        if method == "chat":
            session = params.get("session")
            if session and session in self.pending_chat:
                return self.pending_chat[session]
            result = self.chat(params)
            if session and isinstance(result, Future):
                self.pending_chat[session] = result
                result.add_done_callback(lambda _: self.pending_chat.pop(session, None))
            return result
        if method == "project.add":
            return self.project_add(params["path"])
        if method in ("agent.save", "agent.test", "run.log", "run.stop", "pty.exit"):
            return scrub(self.control(method, params))
        if method == "settings.save":
            result = self.save(params)
            if self.list_runs(active=True):
                self.dispatch()
            elif "project" in params:
                self.emit("changed", {})
            return result
        raise ValueError(f"Unknown method {method}")
