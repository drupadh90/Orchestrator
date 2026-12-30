"""Strict local manifests. Only built-ins can supply executable install or login probes."""
import datetime
import json
import re
import sys
from pathlib import Path

BUNDLE = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[1]))
SCHEMA = json.loads((BUNDLE / "engine/adapter.schema.json").read_bytes())
BUILTINS = BUNDLE / "adapters"


def _validate(value, rule, field="adapter"):
    if "enum" in rule:
        if value not in rule["enum"]:
            raise ValueError(f"Unsupported {field}")
        return
    types = {"string": str, "boolean": bool, "array": list, "object": dict}
    if type(value) is not types[rule["type"]]:
        raise ValueError(f"Expected {rule['type']} for {field}")
    if isinstance(value, dict) and "properties" in rule:
        for name in rule["required"]:
            if name not in value:
                raise ValueError(f"Missing {name}")
        for name, item in value.items():
            if name not in rule["properties"]:
                raise ValueError("Unknown manifest field")
            _validate(item, rule["properties"][name], name)
    if isinstance(value, list):
        if len(value) > rule["maxItems"]:
            raise ValueError(f"Too many {field}")
        for item in value:
            _validate(item, rule["items"], field)
    if isinstance(value, str):
        if (len(value) > rule["maxLength"] or len(value) < rule.get("minLength", 0)
                or any(ord(c) < 32 for c in value)
                or ("pattern" in rule and not re.fullmatch(rule["pattern"], value))):
            raise ValueError(f"Invalid {field}")
        if rule.get("format") == "date":
            datetime.date.fromisoformat(value)


def validate(item, user=False):
    if user and isinstance(item, dict):
        item["status"] = "untested"
    _validate(item, SCHEMA)
    if not user:
        from engine.cli_policy import POLICY
        controls = [item["template"], item["version"], item.get("login", []),
                    item["install"], item.get("register", "")]
        if item["id"] in POLICY:
            if POLICY[item["id"]] != controls:
                raise ValueError("Unreviewed command, installer or probe in built-in adapter")
        elif any(controls[1:]) or (item["template"] and not item.get("preset")):
            raise ValueError("Unreviewed executable adapter")
    if "effort" in item and (user or item["id"] != "codex" or item["effort"] != "-c model_reasoning_effort={effort}"):
        raise ValueError("Only the verified Codex effort option is supported")
    if item["id"] == "all" or not item["name"].strip():
        raise ValueError("Invalid adapter identity")
    if item["status"] == "unsupported" or item.get("preset"):
        if user:
            raise ValueError("User adapters must describe a runnable interface")
        return
    if user:
        from engine import agents
        from engine.config import SENSITIVE
        if item["id"] in agents.BUILTINS:
            raise ValueError("Duplicate or reserved adapter id")
        if item["kind"] in ("api", "http") and not item.get("endpoint"):
            raise ValueError("An endpoint is required")
        if SENSITIVE.search(json.dumps(item, ensure_ascii=False)):
            raise ValueError("Never put credentials in an adapter file")
        if item["install"] or item.get("login") or item.get("register"):
            raise ValueError("Only bundled manifests may run installers or authentication checks")
        if item["version"] and item["version"] != [item["detect"], "--version"]:
            raise ValueError("Only --version may run automatically")
    kind = item["kind"]
    if kind in ("cli", "custom", "acp", "mcp") and not item.get("endpoint"):
        from engine.agents import validate as command
        parts = command(item["template"], protocol=kind in ("acp", "mcp"))
        if parts[0] != item["detect"] or any(v and v[0] != parts[0] for v in
                                            (item["version"], item.get("login"))):
            raise ValueError("Detection, probes and launch must use the same executable")
        if item.get("register"):
            registration = command(item["register"], protocol=True)
            if (user or kind != "cli" or registration[0] != parts[0]
                    or registration.count("{cwd}") != 1 or "{model}" in registration):
                raise ValueError("Only reviewed CLI profiles can register the run directory")
        if "{model}" in parts:
            from engine.agents import _model
            _model(item.get("model"))
        if "{model}" in parts and not item.get("model"):
            raise ValueError("Supply model for {model}")
        if item["extract"] == "json-field" and not item.get("field"):
            raise ValueError("Supply field for JSONL extraction")
    else:
        if kind not in ("api", "http", "mcp") or not item.get("endpoint"):
            raise ValueError("An API, webhook or remote MCP endpoint is required")
        from engine.remote import manifest_record
        if item.get("protocolVersion") == "2026-07-28":
            raise ValueError("Use stdio for MCP 2026-07-28")
        manifest_record(item)
        if kind == "api" and not item.get("model"):
            raise ValueError("Supply a chat model")
        if kind != "api" and "edit-files" in item["capabilities"]:
            raise ValueError("Remote tools have no local editing tools")


def builtins():
    # The freezer already validated these. Extract a single compact index
    # instead of opening a separate small file for every built-in at startup.
    if getattr(sys, "frozen", False):
        records = json.loads((BUNDLE / "adapters.json").read_bytes())
        for key, item in records.items():
            validate(item)
            if item["id"] != key:
                raise ValueError("Bundled adapter index does not match its contents")
        return records, []
    return load(BUILTINS)


def load(folder, user=False, reserved=()):
    records, errors = {}, []
    try:
        paths = sorted(folder.glob("*.json"))
    except OSError:
        return {}, ["Cannot read adapters folder"]
    for path in paths:
        try:
            if not path.is_file() or path.is_symlink():
                raise ValueError("Expected a regular file")
            with path.open("rb") as stream:
                data = stream.read(65537)
            if len(data) > 65536:
                raise ValueError("Manifest exceeds 64 KiB")
            item = json.loads(data.decode("utf-8-sig"))
            # Reject lone surrogates and NaN before they reach SQLite or a JSON-RPC reply.
            json.dumps(item, ensure_ascii=False, allow_nan=False).encode("utf-8")
            validate(item, user)
            key = item["id"]
            if key in records or key in reserved:
                raise ValueError("Duplicate or reserved adapter id")
            records[key] = item
        except (OSError, ValueError, RecursionError, TypeError, OverflowError) as exc:
            detail = str(exc) if type(exc) is ValueError else "Cannot read valid UTF-8 JSON"
            errors.append(f"{path.name}: {detail[:160]}")
    return records, errors
