"""Evidence from local run logs and a deterministic, plain-text reports digest."""
from collections import Counter, defaultdict, deque
import re


_ESCAPES = re.compile(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\)|[@-Z\\-_])")
_FINAL = re.compile(r"^(?:#{1,6}\s*)?(?:final answer|final summary|final response)\s*(?::\s*|$)", re.I | re.M)
_RESULT = re.compile(
    r"^(?:test result:\s*(?:ok|failed)\."
    r"|(?:tests?\s*:?\s+)?\d+\s+(?:tests?\s+)?(?:passed|failed|skipped|errors?|xfailed)\b"
    r"|# (?:pass|fail|skipped) \d+$"
    r"|(?:passed!|failed!)\s*-\s*failed:"
    r"|ran \d+ tests? in [\d.]+s$)", re.I)
_CLAIM = re.compile(
    r"^(?:(?:all |no )?(?:unit |integration )?tests?(?:\s*[:–—]|\s+(?:passed|failed|were|ran|not run)\b)"
    r"|(?:pytest|cargo test|npm test|vitest)\s*[:–—])", re.I)


def _clip(text, limit):
    return text if len(text) <= limit else text[:limit - 1].rstrip() + "…"


def _line(text, limit):
    return _clip(" ".join(text.split()), limit)


def evidence(output: str, answer: str) -> tuple[str, str]:
    """Quote visible results without inferring a test outcome from a CLI exit."""
    output = _ESCAPES.sub("", (output or "")[-524288:]).strip()
    answer = _ESCAPES.sub("", (answer or "")[-524288:]).strip()
    if answer:
        summary = answer
    else:
        final = deque(_FINAL.finditer(output), maxlen=1)
        summary = output[final[0].end():].strip() if final else ""
    if not summary:
        summary = "Terminal excerpt\n" + output[-1200:] if output else "No agent output was recorded."

    lines = deque(maxlen=8)
    omitted = False
    for label, source in (("Log", output), ("Agent", answer)):
        unittest = False
        for raw in source.splitlines():
            line = raw.strip(" \t=*•-")
            if not line:
                continue
            result = _RESULT.match(line) or (unittest and re.match(r"^(?:OK|FAILED)(?:$| \()", line))
            unittest = bool(re.match(r"^Ran \d+ tests? in [\d.]+s$", line))
            if result or _CLAIM.match(line):
                item = f"{label} · {_clip(line, 180)}"
                if item not in lines:
                    omitted |= len(lines) == lines.maxlen
                    lines.append(item)
    tests = ("Earlier results omitted\n" if omitted else "") + "\n".join(lines)
    return _clip(summary, 4000), tests


def _test_signal(tests):
    """Only use runner-style totals from the log to prioritize an inspection."""
    passed = False
    for raw in tests.splitlines():
        line = raw.casefold().removeprefix("log · ")
        if re.search(r"\b[1-9]\d* (?:tests? )?(?:failed|errors?)\b|^# fail [1-9]"
                     r"|^failed[! (]|^test result: failed|^failed: [1-9]"
                     r"|\btests? failed\b|\bfailed:\s*[1-9]", line):
            return "failed"
        if raw.startswith("Agent · ") or not _RESULT.match(line):
            continue
        if re.search(r"\b(?:not run|unverified|incomplete|cancelled|aborted)\b", line):
            return "unknown"
        passed |= bool(re.search(r"\b[1-9]\d* (?:tests? )?passed\b|^# pass [1-9]"
                                 r"|\bpassed:\s*[1-9]", line))
    if passed and "omitted" not in tests and "…" not in tests:
        return "passed"
    return "unknown"


def _paths(files):
    names = sorted(files)
    return ", ".join(_line(name, 64) for name in names[:3]) + (f" +{len(names)-3} more" if len(names) > 3 else "")


def _count(n, noun):
    return f"{n} {noun}" + ("" if n == 1 else "s")


def _group(rows):
    files = Counter(path for row in rows for path in set(row["files"]))
    shared = {path for path, count in files.items() if count > 1}
    signals = [_test_signal(row["tests"]) for row in rows]
    candidates, tested = [], []
    for row, signal in zip(rows, signals):
        name = "@" + row["agent"]
        status = row["status"]
        disposition = row.get("disposition", "")
        if disposition and disposition not in ("pending", "open"):
            status += " · " + disposition
        scope = _paths(set(row["files"]) - shared)
        details = _count(len(row["files"]), "file") if row["files"] else "no files recorded"
        if scope:
            details += " · " + ("unique to this run — " if shared else "") + scope
        if stat := row.get("stat", "").strip():
            details += " · " + _line(stat.splitlines()[-1], 135)
        citation = f" [{row['id']}]" if row.get("id") else ""
        yield f"• {name} · {status} · {row['duration']:.1f}s{citation} · {details}"
        yield "  " + _line(row["summary"], 260)
        yield "  " + (_line(row["tests"], 200) or "No test results captured.")
        if (row["status"] == "succeeded" and row["files"] and
                disposition not in ("discarded", "archived", "merged", "kept")):
            candidates.append(name)
            if signal == "passed":
                tested.append(name)

    if len(rows) > 1:
        summaries = {row["summary"].strip() for row in rows}
        if len(summaries) == 1:
            summary = summaries.pop()
            if summary and not summary.startswith(("Terminal excerpt", "No agent output")):
                yield "The recorded summaries match word for word."
        elif not files:
            yield "The responses differ. Review the claims side by side."
        if shared:
            yield "Shared files — " + _paths(shared) + ". Compare the edits for agreement."
        elif all(row["files"] for row in rows):
            yield "Different scope — the recorded file lists do not overlap."
        if "failed" in signals and "passed" in signals:
            yield "Test results differ. Check whether the agents ran the same suites."
        if len(tested) == 1:
            yield (f"Review {tested[0]} first. It is the only available successful change with "
                   "positive test totals and no captured failures.")
        elif len(tested) > 1:
            yield "Several changes have positive test totals. Counts alone cannot establish a winner."
        elif candidates:
            yield "No clear winner. The captured tests do not establish a passing candidate."

    if any(row["status"] == "submitted" for row in rows):
        yield "Submission received. Check the provider for completion before resubmitting."
    if candidates:
        if "failed" in signals:
            yield "Decision — investigate the reported failures before accepting changes."
        elif not tested:
            yield "Decision — verify the changes with project tests before choosing what to keep."
        elif len(candidates) > 1:
            yield "Decision — compare the diffs and run the same checks before choosing a version."
        else:
            yield "Decision — inspect the diff and decide whether to keep the changes."
    elif any(row["status"] not in ("succeeded", "submitted") for row in rows):
        yield "Decision — inspect the incomplete runs and decide whether to retry."
    elif not files:
        yield "Review the responses. No file changes were recorded for comparison."


def digest(reports: list[dict]) -> str:
    """Keep task groups separate even when two prompts or project names match."""
    if not reports:
        return "No completed reports match this request."
    groups = defaultdict(list)
    checks = Counter()
    outcomes = Counter()
    for row in reports:
        if row.get("test"):
            checks[(row["agent"], row["status"])] += 1
            continue
        groups[(row["project"], row["taskId"])].append(row)
        outcomes[row["status"]] += 1
    header = [_count(len(groups), "task"), _count(outcomes.total(), "run")]
    header.extend(f"{n} {state}" for state, n in sorted(outcomes.items()))
    sections = [" · ".join(header)]
    if checks:
        sections.append("Connection checks\n" + " · ".join(
            f"@{name} {n} {status}" for (name, status), n in sorted(checks.items())))
    remaining = 48000 - sum(map(len, sections))
    projects = {project for project, _ in groups}
    for index, ((project, _), rows) in enumerate(groups.items(), 1):
        title = f"{index}. {_line(rows[0]['task'], 180)}"
        if len(projects) > 1:
            title += f" · {_line(project, 100)}"
        section = "\n".join([title, *_group(rows)])
        remaining -= len(section) + 2
        if remaining < 0:
            sections.append(f"{_count(len(groups)-index+1, 'task')} omitted for length. Narrow the report filter.")
            break
        sections.append(section)
    return "\n\n".join(sections)
