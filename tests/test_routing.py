import pytest

from engine.routing import route


CATALOG = [
    {"id": "claude", "name": "Claude Code"},
    {"id": "codex", "name": "Codex"},
    {"id": "grok", "name": "Grok Build"},
    {"id": "agy", "name": "Antigravity"},
    {"id": "reviewer-1", "name": "Review Bot", "aliases": ["Scout"]},
]


@pytest.mark.parametrize("text,agent,task", [
    (" @CLAUDE review the auth code and report bugs  ", "claude", "review the auth code and report bugs"),
    ("@grok build a dashboard", "grok", "build a dashboard"),
    ("@Grok Build review a dashboard", "grok", "review a dashboard"),
    ("@Claude Code review this", "claude", "review this"),
    ("@claude code a solution", "claude", "code a solution"),
    ("@all implement this feature, best version wins", "all", "implement this feature, best version wins"),
    ("@codex: fix reports.py", "codex", "fix reports.py"),
    ("@codex, summarise all reports", "codex", "summarise all reports"),
    ("@claude\nBuild\n  the @all page", "claude", "Build\n  the @all page"),
    ("@Antigravity build UI", "agy", "build UI"),
    ("@reviewer-1 plan a test", "reviewer-1", "plan a test"),
    ("@review bot verify", "reviewer-1", "verify"),
    ("@review-bot verify", "reviewer-1", "verify"),
    ("@scout verify", "reviewer-1", "verify"),
    ("ask Claude Code to summarise a file", "claude", "summarise a file"),
    ("Tell Codex to build a landing page using these references", "codex", "build a landing page using these references"),
    ("Please ASK @GROK to list reports in src", "grok", "list reports in src"),
    ("Ask codex about the bug", "codex", "about the bug"),
    ("tell all to review the diff", "all", "review the diff"),
])
def test_explicit_destination(text, agent, task):
    assert route(text, CATALOG) == {"kind": "task", "agent": agent, "task": task}


@pytest.mark.parametrize("text,agent,today", [
    ("summarise", "", False),
    ("Summarize all reports", "", False),
    ("reports", "", False),
    ("SUMMARY", "", False),
    ("Summary of all agent reports from today", "", True),
    ("What did Grok report?", "grok", False),
    ("What did Grok report? Summarise all agent reports from today", "", True),
    ("What did @Grok report today?", "grok", True),
    ("Today's reports", "", True),
    ("Please summarise all agent reports", "", False),
    ("show me today’s reports", "", True),
    ("reports from @claude", "claude", False),
    ("reports by codex today", "codex", True),
    ("Summary for @all", "", False),
    ("summarize Grok’s reports", "grok", False),
    ("summary of Review Bot reports", "reviewer-1", False),
    ("Today, what did Scout report?", "reviewer-1", True),
])
def test_report_queries(text, agent, today):
    assert route(text, CATALOG) == {"kind": "summary", "agent": agent, "today": today}


@pytest.mark.parametrize("text", [
    "Review this file", "tell the team to work with Claude", "somebody@codex.com",
    "Explain @all in the docs", "summarise these source files", "Fix the reports page",
    "Build a new summary", "What did the editor report?", "reports.py",
    "Summary of release notes", "What did Grok report? Fix it",
])
def test_never_guesses_a_target(text):
    assert route(text, CATALOG) == {"kind": "pick", "task": text}
    assert route("review", [CATALOG[0]]) == {"kind": "pick", "task": "review"}


@pytest.mark.parametrize("text", [
    "", "   ", None, "a\0b", "@codex", "@all:", "tell Grok to", "@",
    "@misspelled run this", "@codex-extra review", "@alliance approve",
    "ask @unknown to review", "reports for @unknown",
])
def test_invalid_requests_fail_closed(text):
    with pytest.raises(ValueError):
        route(text, CATALOG)


def test_ambiguous_display_names_require_an_id():
    agents = CATALOG + [{"id": "second", "name": "Review Bot"}]
    with pytest.raises(ValueError, match="Multiple agents"):
        route("@Review Bot run", agents)
    assert route("@second run", agents)["agent"] == "second"


def test_summaries_and_explicit_all_do_not_require_connected_agents():
    assert route("reports", [])["kind"] == "summary"
    assert route("@all run", [])["agent"] == "all"
