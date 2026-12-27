"""SQLite-backed application state. Only the worker opens this database."""
import json
import sqlite3
from pathlib import Path

from engine.discovery import Discovery
from engine.runs import Runs
from engine.chat import Chat
from engine.reports import Reports
from engine.models import Models
from engine.config import Config, data_root


class Service(Discovery, Runs, Chat, Reports, Models, Config):
    def __init__(self, root: Path, emit, post=None):
        self.emit = emit
        self.post = post
        self.home = root.resolve()
        self.home.mkdir(parents=True, exist_ok=True)
        self.open_root(data_root(self.home))

    def open_root(self, root: Path):
        if hasattr(self, "db"):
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

    def get(self, key, fallback=None):
        row = self.db.execute("SELECT value FROM prefs WHERE key=?", (key,)).fetchone()
        return json.loads(row[0]) if row else fallback

    def put(self, key, value):
        self.db.execute("INSERT OR REPLACE INTO prefs VALUES(?, ?)", (key, json.dumps(value)))

    def settings(self):
        return dict({"concurrency": 1, "perAgent": 1, "theme": "dark", "conductor": "", "project": ""},
                    **self.get("settings", {}), dataDir=str(self.root))

    def save(self, changes):
        for key, value in changes.items():
            if key in ("concurrency", "perAgent"):
                if type(value) is not int or not 1 <= value <= 16:
                    raise ValueError("Choose a limit from 1 to 16")
            elif key == "project" and value in self.get("projects", []):
                self._project_cache.pop(value, None)
                continue
            elif key == "conductor":
                if value and (self.agent(value)["type"] != "api" or self.agent(value).get("remoteAction") or not self.agent(value)["connected"]):
                    raise ValueError("Test and connect the conductor model before enabling Smart Mode")
            elif key != "theme" or value not in ("dark", "light"):
                raise ValueError(f"Invalid setting {key}")
        self.put("settings", self.get("settings", {}) | changes)
        return self.settings()

    def call(self, method, params):
        if method == "hello":
            return {"protocol": 1}
        if method in ("config.export", "config.import", "settings.location"):
            return self.configure(method, params)
        if method == "prepare":
            # Prewarm SQLite and manifests alongside WebView2. Do not start subprocesses yet.
            return True
        if method == "bootstrap":
            self.discover(params.get("rescan"))
            return dict(settings=self.settings(), agents=self.catalog(),
                        projects=self.projects(params.get("rescan")), messages=self.messages(),
                        runs=self.list_runs(), reports=self.inbox())
        if method in ("agent.plan", "agent.install"):
            return self.installation(method, params)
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
