import pytest

from engine.digest import digest, evidence


def report(agent="codex", **changes):
    return dict(agent=agent, taskId="one", project="repo", task="Harden sign-in",
                id=agent, summary="Added token expiry", files=["login.py"], tests="",
                duration=1.23, status="succeeded", disposition="pending", test=False) | changes


def test_explicit_answer_has_priority_and_preserves_formatting():
    summary, tests = evidence("thinking\n\x1b[32m2 passed in 0.4s\x1b[0m\nFinal answer: old",
                              "\nUpdated the login handler.\n\nTests passed.\n")
    assert summary == "Updated the login handler.\n\nTests passed."
    assert tests == "Log · 2 passed in 0.4s\nAgent · Tests passed."


@pytest.mark.parametrize("marker", ["Final answer:", "## Final summary\n", "FINAL RESPONSE: "])
def test_explicit_sections(marker):
    assert evidence("Progress...\nFinal answer: initial\n" + marker + "Done", "") == ("Done", "")


@pytest.mark.parametrize("log", [
    "OK", "I should run pytest", "npm test", "Build passed", "Added tests to tests.py",
    "run: pytest -q", "Fix 2 failed tests", "Test case 2", "The tool exited with code 0.",
])
def test_no_passing_results_inferred_from_other_output(log):
    assert evidence(log, "") == ("Terminal excerpt\n" + log, "")


@pytest.mark.parametrize("result", [
    "=== 10 passed in 0.15s ===", "test result: ok. 4 passed; 0 failed; 0 ignored",
    "Tests  1 failed | 5 passed (6)", "Tests: 2 passed, 2 total", "Ran 5 tests in 0.5s\n\nOK",
    "# pass 4\n# fail 1", "Failed! - Failed: 1, Passed: 3", "Tests not run",
])
def test_runner_totals_and_explicit_claims_are_quoted(result):
    _, tests = evidence(result, "")
    assert tests.splitlines() == ["Log · " + line.strip(" =") for line in result.splitlines() if line]


def test_empty_and_very_large_output():
    assert evidence("", "") == ("No agent output was recorded.", "")
    log = "\n".join(f"{i} passed {'a' * 1000}" for i in range(1000))
    summary, tests = evidence(log, "z" * 5000)
    assert len(summary) <= 4000 and summary.endswith("…")
    assert len(tests) < 1800 and "999 passed" in tests and "omitted" in tests
    excerpt, _ = evidence(log, "")
    assert len(excerpt) <= 1230 and excerpt.startswith("Terminal excerpt")


def test_decision_uses_same_task_file_overlap_and_test_totals():
    rows = [
        report(tests="Log · 5 passed in 0.3s", files=["login.py", "token.py"]),
        report("claude", tests="Log · 1 failed, 4 passed", summary="Refactored login"),
    ]
    text = digest(rows)
    assert "1 task · 2 runs · 2 succeeded" in text
    assert "Added token expiry" in text and "Refactored login" in text
    assert "Shared files — login.py" in text and "unique to this run — token.py" in text
    assert "Test results differ" in text and "Review @codex first" in text
    assert "investigate" in text
    assert digest(rows) == text


@pytest.mark.parametrize("tests", [
    "Agent · 200 passed", "No tests run", "0 passed", "1 passed, 1 failed", "Tests passed",
    "test result: FAILED. 1 passed; 3 failed", "Earlier results omitted\nLog · 4 passed", "",
])
def test_weak_or_conflicting_evidence_never_ranks_versions(tests):
    text = digest([report(tests=tests), report("claude", files=["account.py"])])
    assert "No clear winner" in text and "Review @" not in text
    assert "do not overlap" in text


@pytest.mark.parametrize("changes", [
    {"disposition": "archived"}, {"disposition": "discarded"}, {"disposition": "merged"},
    {"status": "stopped"}, {"status": "failed"}, {"files": []},
])
def test_non_candidates_cannot_be_recommended(changes):
    text = digest([report(tests="Log · 12 passed", **changes), report("grok")])
    assert "Review @codex first" not in text


def test_equal_or_unequal_test_counts_do_not_break_ties():
    text = digest([report(tests="100 passed"), report("review", tests="1 passed")])
    assert "Counts alone" in text and "Review @" not in text


def test_identical_summaries_and_missing_diff_notes_are_visible():
    text = digest([report(stat="login.py | +1\n1 file changed, 1 insertion(+)"),
                   report("review", files=[], stat="Could not capture run evidence: moved")])
    assert "match word for word" in text
    assert "1 file changed, 1 insertion(+)" in text
    assert "Could not capture run evidence: moved" in text


def test_disagreement_in_text_is_not_misread_as_a_factual_dispute():
    text = digest([report(files=[]), report("review", files=[], summary="Set a token expiry")])
    assert "responses differ" in text and "disagree" not in text


def test_task_and_project_identity_matter_more_than_equal_prompts():
    text = digest([report(), report("grok", taskId="two"), report("claude", project="different")])
    assert "3 tasks · 3 runs" in text
    assert "Shared files" not in text and "No clear winner" not in text
    assert "repo" in text and "different" in text


def test_checks_are_separate_from_coding_reports():
    text = digest([report(), report("bot", test=True), report("bot", test=True, status="failed")])
    assert "1 task · 1 run · 1 succeeded" in text
    assert "Connection checks" in text and "@bot 1 succeeded" in text and "@bot 1 failed" in text
    assert "Shared files" not in text
    assert "No completed reports" in digest([])


def test_large_history_is_explicitly_shortened_between_tasks():
    text = digest([report(taskId=str(i)) for i in range(1000)])
    assert "1000 tasks" in text and "omitted" in text and len(text) < 49000
