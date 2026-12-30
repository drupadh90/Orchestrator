"""Objective coding checks. A model cannot provide a command line or a path to read."""
import re
from pathlib import Path, PureWindowsPath

from engine import agents
from engine.config import SENSITIVE

# Only use the exact commands shown in the plan. Project tests can execute code,
# so the plan still requires user approval to run them.
COMMANDS = {
    "test: python -m pytest -q": ("python", "-m", "pytest", "-q"),
    "test: npm test": ("npm", "test"),
    "test: cargo test": ("cargo", "test"),
    "test: go test ./...": ("go", "test", "./..."),
    "build: npm run build": ("npm", "run", "build"),
    "build: cargo build": ("cargo", "build"),
    "build: go build ./...": ("go", "build", "./..."),
}
_FILES = re.compile(
    r"\b(?:create|add|make|write|edit|change|update|modify|fix|replace|generate)\s+"
    r"(?:(?:a|an|the|new|text|file|named|called)\s+)*"
    r"[\x60'\"]?((?:[a-z0-9_-]+/)*[a-z0-9_-][a-z0-9_.-]*\.[a-z0-9_-]+)[\x60'\"]?",
    re.I)
_CONTENT = re.compile(
    r"^\s+(?:with|containing|that (?:says|reads)|to contain|equal to)\s+"
    r"(?:(?:exactly|only|the|exact|ASCII|UTF-8|bytes?|text|contents?|string)\s+)*"
    r"(?P<value>.+)", re.I)
_BLOCKED = re.compile(
    r"(?im)^\s*(?:(?:error|fatal|warning|terminal excerpt)[:!]\s*)?(?:approval (?:required|needed|denied|requested)|requires? (?:your )?(?:approval|permission)|"
    r"permission denied|read-only sandbox|please (?:log|sign) in|not (?:authenticated|logged in)|"
    r"login required|missing api key|enter (?:your )?(?:password|api key)|"
    r"insufficient (?:funds|quota|credits)|billing (?:limit|error)|"
    r"confirm (?:this |the )?(?:purchase|deletion|payment|push|merge)|"
    r"(?:can|may|should) I (?:push|merge|delete|spend))\b")


def blocked(output):
    return bool(_BLOCKED.search(output))


def _path(name):
    return (len(name) <= 200 and all(
        re.fullmatch(r"[a-zA-Z0-9_-][a-zA-Z0-9_.-]*", part) and not part.endswith(".")
        and not PureWindowsPath(part).is_reserved() for part in name.split("/")))


def _literal(rest):
    """Return the exact text and the offset where instructions resume."""
    if rest[0] in "\"'\x60“‘":
        end = {"“": "”", "‘": "’"}.get(rest[0], rest[0])
        value, closed, _ = rest[1:].partition(end)
        return (value, len(value) + 2) if closed else (None, 0)
    match = re.search(r"[.,;]\s+|\s+\(|\s+(?:and|then) (?:run|report|test|build|check|verify)\b", rest, re.I)
    end = match.start() if match else len(rest)
    return rest[:end].strip().rstrip(".") or None, end


def _directives(text):
    # Require a positive instruction. A command name in documentation, a
    # quotation or a negated request must never become a host-side check.
    text = re.sub(r'''"[^"]*"|(?<!\w)'[^']*'|“[^”]*”|‘[^’]*’|\x60[^\x60]*\x60''', " ", text)
    for sentence in re.split(r"[.!?]\s+|[;\n]", text):
        if re.search(r"\b(?:not|never|without|avoid|skip(?:ped|ping)?|except|no|cannot|dont|\w+n['’]t)\b",
                     sentence, re.I):
            continue
        for clause in re.split(r",|\b(?:and|then)\b", sentence, flags=re.I):
            match = re.match(
                r"\s*(?:goal:\s*)?(?:@[\w.-]+\s+)?(?:please\s+)?"
                r"(?:(?:ask|have|tell|get|use)\s+@?[\w.-]+\s+(?:to\s+)?)?"
                r"(?:run|rerun|execute|pass|fix|check|verify)\s+(?:(?:the|all|failing)\s+)*(.*)", clause, re.I)
            if match:
                yield match[1]


def criteria_for(task, project_path):
    """Turn the actual request into inspectable checks, or ask for clarification."""
    checks = []
    instructions = []
    start = 0
    for match in _FILES.finditer(task):
        if match.start() < start:
            continue
        name = match[1]
        if not _path(name):
            return []
        rest = task[match.end():]
        content = _CONTENT.match(rest)
        if content:
            value, length = _literal(content["value"])
            if value is None or len(value) > 500 or SENSITIVE.search(value):
                return []
            checks.append(f"exact: {name} = {value}")
            offset = match.end() + content.start("value")
            instructions.append(task[start:offset])
            start = offset + length
        else:
            checks.append("file: " + name)
    instructions.append(task[start:])
    directives = list(_directives(" ".join(instructions)))
    project = Path(project_path)
    for purpose in ("test", "build"):
        explicit = [key for key in COMMANDS if key.startswith(purpose + ": ")
                    and any(re.match(re.escape(key.split(": ")[1].removesuffix(" ./...")) + r"\b", d, re.I)
                            for d in directives)]
        if purpose == "test" and any(re.match(r"(?:python -m )?pytest\b(?!\.\w)", d, re.I) for d in directives):
            explicit.append("test: python -m pytest -q")
        if explicit:
            checks.extend(explicit)
        elif any(re.match(purpose + r"s?\b(?!\.\w)", d, re.I) for d in directives):
            if (project / "package.json").is_file():
                checks.append("test: npm test" if purpose == "test" else "build: npm run build")
            elif (project / "Cargo.toml").is_file():
                checks.append(f"{purpose}: cargo {purpose}")
            elif (project / "go.mod").is_file():
                checks.append(f"{purpose}: go {purpose} ./...")
            elif purpose == "test" and any((project / p).exists() for p in ("pyproject.toml", "tests", "pytest.ini")):
                checks.append("test: python -m pytest -q")
            else:
                return []
    if not checks or len(checks) > 8:
        return []
    if not any(c.startswith(("exact:", "file:")) for c in checks) and re.search(
            r"\b(?:fix|add|create|implement|modify|update|change|write|repair|refactor)\b", task, re.I):
        checks.insert(0, "tracked changes")
    return list(dict.fromkeys(checks))


def validate(checks):
    if not isinstance(checks, list) or not 1 <= len(checks) <= 8:
        raise ValueError("Specify a file, test or build to verify")
    for check in checks:
        if check in COMMANDS or check == "tracked changes":
            continue
        kind, _, payload = check.partition(": ")
        name, sep, value = payload.partition(" = ")
        if (kind not in ("file", "exact") or not _path(name) or bool(sep) != (kind == "exact")
                or len(value) > 500 or SENSITIVE.search(value) or any(ord(c) < 32 for c in value)):
            raise ValueError("Unsupported verification criterion")


def command(check):
    name, *args = COMMANDS[check]
    path = agents.executable(name)
    if not path:
        raise ValueError(f"Install {name} to verify the project")
    return agents.launch_path(path) + args


def files(run, report):
    """Check reviewed Git paths and exact file bytes. Never follow user-controlled links."""
    results = []
    for check in run["goal"]["criteria"]:
        if check in COMMANDS:
            continue
        if check == "tracked changes":
            ok = bool(report["files"])
        else:
            kind, _, payload = check.partition(": ")
            name, _, content = payload.partition(" = ")
            cwd = Path(run["cwd"])
            path = cwd / name
            ok = (name in report["files"] and path.is_file() and path.resolve() == path
                  and path.stat().st_nlink == 1)
            if ok and kind == "exact":
                expected = content.encode("utf-8")
                with path.open("rb") as stream:
                    ok = stream.read(len(expected) + 1) == expected
        results.append(("PASS " if ok else "FAIL ") + check)
    return results


def safe_line(text, limit=240):
    # Never forward arbitrary multiline terminal output as correction instructions.
    line = " ".join(text.split())
    return "[credential withheld]" if SENSITIVE.search(line) else line[:limit]


def outcome(check, packet, output):
    ok = packet.get("code") == 0 and not packet.get("error") and not packet.get("stopped")
    if check.startswith("test:") and re.search(r"(?i)\b(?:no tests (?:found|ran|collected)|[1-9]\d* failed)\b", output):
        ok = False
    lines = output.splitlines()
    failed = next((l for l in reversed(lines) if re.search(r"(?i)^(?:FAILED |FAIL |error:|AssertionError)", l)), "")
    details = safe_line(packet.get("error") or failed or (lines[-1] if lines else ""))
    return f"{'PASS' if ok else 'FAIL'} {check} (exit {packet.get('code')}) {details}".strip()
