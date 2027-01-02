"""Move between local workspaces and exchange credential-free agent metadata."""
import json
import os
import re
import sqlite3
import uuid
from pathlib import Path

from engine import agents

LIMIT = 1024 * 1024
OPTIONS = {"theme", "concurrency", "perAgent"}
SENSITIVE = re.compile(
    r"(?i)(?:--?(?:api[-_]?key|token|password|access[-_]?token|secret|authorization)\b"
    r"|(?:api[-_]?key|token|password|secret|authorization)\s*[:=]|bearer\s+"
    r"|\b(?:sk-|xai-|AIza|gh[pousr]_|github_pat_)[A-Za-z0-9_-]{12,}|://[^/\s]+:[^/\s]+@)"
)


def _local(value):
    if not isinstance(value, (str, Path)) or not value:
        raise ValueError("Select a local path")
    path = Path(value)
    if (not path.is_absolute() or ".." in path.parts or path.drive.startswith("\\\\")
            or any(":" in part for part in path.parts[1:])):
        raise ValueError("Use an absolute local path")
    for part in (path, *path.parents):
        if part.is_symlink() or part.is_junction():
            raise ValueError("Choose a path without symbolic links or junctions")
    return path


def _workspace(path, home):
    folder = _local(path)
    if not folder.is_dir():
        raise ValueError("Choose an existing directory")
    for name in ("logs", "checks", "worktrees", "workspace.sqlite3",
                 "workspace.sqlite3-wal", "workspace.sqlite3-shm", "workspace.sqlite3-journal"):
        _local(folder / name)
    if folder != home and any(folder.iterdir()):
        db = folder / "workspace.sqlite3"
        if not db.is_file():
            raise ValueError("Choose an empty folder or an existing workspace")
        try:
            source = sqlite3.connect(db.as_uri() + "?mode=ro", uri=True)
            try:
                known = source.execute("SELECT value FROM prefs WHERE key='workspaceFormat'").fetchone()
            finally:
                source.close()
        except sqlite3.Error:
            known = None
        if known != ("1",):
            raise ValueError("This folder does not contain a recognized workspace")
    return folder


def _read(file, limit=LIMIT):
    if not file.is_file():
        raise ValueError("Choose a regular JSON file")
    with file.open("rb") as stream:
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise ValueError("Configuration file is too large")
    try:
        return json.loads(data)
    except (ValueError, RecursionError):
        raise ValueError("Invalid configuration JSON") from None


def scrub(value):
    if isinstance(value, str):
        return "[withheld]" if SENSITIVE.search(value) else value
    if isinstance(value, list):
        return [scrub(x) for x in value]
    if isinstance(value, dict):
        return {k: ({} if k == "env" else scrub(v)) for k, v in value.items()}
    return value


def data_root(home: Path, warn=None) -> Path:
    home = _local(home)
    try:
        pointer = _local(home / "location.json")
        if pointer.exists():
            selected = _read(pointer, 16384)
            target = _workspace(selected["path"], home)
            if target != home and not (target / "workspace.sqlite3").is_file():
                raise ValueError("Selected workspace database is missing")
            return target
        if (home / ".location-set").exists() or (home / "workspace.sqlite3").exists():
            # Older workspaces predate the marker. Do not assume an existing
            # database is the user's last selection when the pointer is gone.
            if warn:
                warn("Workspace pointer is missing. Showing the default folder. Confirm the workspace in Settings.")
            return home
        # Record the default on first launch so subsequent starts can distinguish
        # a deliberate default from a lost legacy pointer. Never replace a choice.
        if home.is_dir():
            with pointer.open("x", encoding="utf-8") as stream:
                json.dump({"path": str(home)}, stream)
    except (KeyError, TypeError, ValueError, OSError, RecursionError):
        if warn:
            warn("Saved workspace unavailable or invalid. Showing the default folder. Reconnect the drive or choose a workspace in Settings.")
    return home


def _metadata(item):
    if not isinstance(item, dict):
        raise ValueError("Invalid agent configuration")
    kind = item.get("type")
    keys = {"id", "type", "name"} | ({"model", "provider"} if kind == "api" else {"template"})
    if set(item) != keys or not all(isinstance(v, str) for v in item.values()):
        raise ValueError("Only agent names, command templates and model metadata are supported")
    key = item["id"]
    if (not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,38}[a-z0-9])?", key)
            or key == "all" or not item["name"].strip() or len(item["name"]) > 80
            or (key in agents.CATALOG) != (kind == "cli")):
        raise ValueError("Invalid agent identity")
    if key in agents.BUILTINS and kind != "cli":
        raise ValueError("Reserved built-in agent ID")
    if any(SENSITIVE.search(v) or any(ord(c) < 32 for c in v) for v in item.values()):
        raise ValueError("Remove credentials or control characters from the configuration")
    record = dict(item, env={})
    if kind == "api":
        from engine.providers import PROVIDERS
        from engine import remote
        if item["provider"] in remote.PROVIDERS:
            remote.parts(item["provider"], item["model"])
        elif item["provider"] not in PROVIDERS or not re.fullmatch(r"[\w@][\w@.:/~+-]{0,179}", item["model"]):
            raise ValueError("Invalid provider or model identifier")
        record.update(path=None, error=None, url="", version=None, template="", status="configured")
    elif kind in ("cli", "custom"):
        if len(item["template"]) > 4096:
            raise ValueError("The command template is too long")
        agents.validate(item["template"], agent_id=key)
        path = agents.resolve(item["template"])
        if kind == "cli":
            record["name"] = agents.CATALOG[key][0]
        else:
            record.update(path=path, error=None, url="", version=None,
                          status="detected" if path else "not installed")
    else:
        raise ValueError("Unsupported agent type")
    return record


class Config:
    def _switch(self, path):
        home = self.home
        pointer = _local(home / "location.json")
        folder = _workspace(path, home)
        if folder != self.root or self.warning:
            pending = home / f"location-{uuid.uuid4().hex}.tmp"
            try:
                with pending.open("x", encoding="utf-8") as stream:
                    json.dump({"path": str(folder)}, stream)
                    stream.flush()
                    os.fsync(stream.fileno())
                if folder != self.root:
                    self.open_root(folder, pending, pointer)
                else:
                    pending.replace(pointer)
                self.warning = ""
                try:
                    _local(home / ".location-set").touch()
                except OSError:
                    self.warn("Cannot write workspace recovery marker.")
            finally:
                pending.unlink(missing_ok=True)
        self.emit("changed", {})
        return self.settings()

    def _export(self, file):
        prefs = self.settings()
        records = []
        for key, agent in self.get("agents", {}).items():
            item = dict(id=key, type=agent.get("type", "cli"), name=agent["name"])
            if item["type"] == "api":
                item.update(provider=agent["provider"], model=agent["model"])
            else:
                item.update(template=agent["template"])
            _metadata(item)
            records.append(item)
        data = dict(version=1, settings={k: prefs[k] for k in sorted(OPTIONS)}, agents=records)
        body = json.dumps(data, indent=2).encode("utf-8")
        if len(body) > LIMIT:
            raise ValueError("Configuration is too large to export")
        try:
            with file.open("xb") as stream:
                stream.write(body)
        except FileExistsError:
            raise ValueError("Choose a new filename to keep the existing file intact") from None

    def _import(self, file):
        data = _read(file)
        if (not isinstance(data, dict) or set(data) != {"version", "settings", "agents"}
                or type(data["version"]) is not int or data["version"] != 1
                or not isinstance(data["settings"], dict) or set(data["settings"]) - OPTIONS
                or not isinstance(data["agents"], list)):
            raise ValueError("Unsupported configuration format or settings")
        records = self.get("agents", {})
        connected = self.get("connected", {})
        seen = set()
        for item in data["agents"]:
            entry = _metadata(item)
            key = entry["id"]
            if key in seen or (key in records and records[key].get("type", "cli") != entry["type"]):
                raise ValueError("This import contains conflicting agent identities")
            seen.add(key)
            records[key] = entry
            connected[key] = False
        self.db.execute("BEGIN")
        try:
            self.save(data["settings"] | {"conductor": ""})
            self.put("agents", records)
            self.put("connected", connected)
            self.db.execute("COMMIT")
        except Exception:
            self.db.execute("ROLLBACK")
            raise
        self.emit("changed", {})

    def configure(self, method, p):
        if method in ("settings.location", "config.import") and (
                self.requests or self.list_runs(active=True) or getattr(self, "connect_busy", False)
                or getattr(self, "voice_active", False)):
            raise ValueError("Finish all runs and model requests before changing the workspace")
        path = _local(p["path"])
        if method == "settings.location":
            return self._switch(path)
        if path.suffix.lower() != ".json" or path == self.home / "location.json":
            raise ValueError("Choose a JSON configuration file")
        if method == "config.export":
            return self._export(path)
        if method == "config.import" and p.get("confirmed") is True:
            return self._import(path)
        raise ValueError("Confirm that you trust the command templates before importing")
