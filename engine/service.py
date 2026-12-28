"""SQLite-backed application state. Only the worker opens this database."""
import json
import sqlite3
from pathlib import Path

from engine.discovery import Discovery
from engine.goals import Goals
from engine.brain import Brain, LIMITS, TIERS, can_conduct
from engine.runs import Runs
from engine.chat import Chat
from engine.reports import Reports
from engine.models import Models
from engine.config import Config, data_root


class Service(Brain, Goals, Discovery, Runs, Chat, Reports, Models, Config):
    def __init__(self, root: Path, emit, post=None):
        self.emit = emit
        self.post = post
        self.home = root.resolve()
        self.home.mkdir(parents=True, exist_ok=True)
        self.open_root(data_root(self.home))

    def open_root(self, root: Path):
        if hasattr(self, "db"):
            self.local.close()
            self.db.close()
        self.root = root
        self.init_models()
        root.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(root / "workspace.sqlite3", isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
            PRAGMA foreign_keys = ON;
            CREATE TABLE IF NOT EXISTS prefs(key TEXT PRIMARY KEY,value TEXT NOT NULL);
        """)
        self.load_adapters()
        self.init_runs()
        self.init_chat()
        self.init_reports()
        self.init_brain()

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
            return dict(settings=self.settings(), agents=self.catalog(), brain=self.local.status(),
                        projects=self.projects(params.get("rescan")), messages=self.messages(),
                        runs=self.list_runs(), reports=self.inbox())
        if method in ("agent.plan", "agent.install"):
            return self.installation(method, params)
        if method == "goal.control":
            return self.goal_control(params)
        if method == "history":
            return self.history(params)
        if method == "reports.summary":
            return self.summarize(params)
        if method == "credential.reply":
            return self.authorize(params)
        if method == "agent.save" and params.get("type") == "api":
            return self.save_model(params)
        if method == "report.diff":
            return self.diff(params["id"])
        if method == "report.action":
            return self.action(params)
        if method == "chat":
            return self.chat(params)
        if method == "project.add":
            return self.project_add(params["path"])
        if method in ("agent.save", "agent.test", "run.log", "run.stop", "pty.exit"):
            return self.control(method, params)
        if method == "settings.save":
            result = self.save(params)
            if self.list_runs(active=True):
                self.dispatch()
            elif "project" in params:
                self.emit("changed", {})
            return result
        raise ValueError(f"Unknown method {method}")
