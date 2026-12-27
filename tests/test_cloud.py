"""Offline tests for approved remote submissions. No provider requests."""
import json
import threading
from contextlib import nullcontext
from unittest.mock import Mock, call

import pytest

from engine import cloud, remote

GITHUB = "https://api.github.com/agents/repos/example/project/tasks"
JULES = "https://jules.googleapis.com/v1alpha"
TARGET = "example/project@feature/test"
SOURCE = {"name": "sources/github/Example/Project", "githubRepo": {
    "owner": "Example", "repo": "Project",
    "defaultBranch": {"displayName": "main"},
    "branches": [{"displayName": "feature/test"}],
}}


def submit(provider, request, *, cancel=None, test=False, emit=None):
    return cloud.execute(provider, TARGET, "Review this project", cancel or threading.Event(),
                         emit or Mock(), request, test=test)


def test_target_grammar():
    assert cloud.target(TARGET) == ("example", "project", "feature/test")
    for bad in (None, "", "example/project", "example/project@", "../project@main",
                "example/..@main", "example/project@feature/../a", "example/proj@a//b",
                "example/repo@HEAD", "example/repo@refs/heads/main", "x/y@.secret",
                "x/y@main.lock", "x/y@--opt", "x/y@main\n", "a/b?u@dev", "x/y@%2e",
                "https://github.com/example/project@main", "x/y@one@two"):
        with pytest.raises(ValueError):
            cloud.target(bad)


def test_connection_checks_read_only():
    request = Mock(return_value={"tasks": []})
    assert submit("copilot-cloud", request, test=True) == "OK"
    request.assert_called_once_with("GET", GITHUB + "?per_page=1")
    request = Mock(return_value={"sources": [SOURCE]})
    assert submit("jules", request, test=True) == "OK"
    request.assert_called_once_with("GET", JULES + "/sources?pageSize=100")
    for provider in ("copilot-cloud", "jules"):
        with pytest.raises(ValueError):
            submit(provider, Mock(return_value={"error": "denied"}), test=True)


def test_copilot_receipt_contains_only_the_confirmed_task():
    request = Mock(return_value={"state": "queued", "id": "ab-123", "html_url": "https://bad.invalid/",
                                 "name": "Untrusted title", "prompt": "Private prompt"})
    result = submit("copilot-cloud", request)
    request.assert_called_once_with("POST", GITHUB, {
        "prompt": "Review this project", "base_ref": "feature/test", "create_pull_request": False,
    })
    assert "https://github.com/example/project/copilot/tasks/ab-123" in result
    assert "Submitted" in result and "Completion has not been verified" in result
    assert not any(word in result for word in ("bad.invalid", "Untrusted", "Private"))


def test_jules_uses_matching_source_and_branch_and_requires_plan_approval():
    request = Mock(side_effect=[
        {"sources": [{"name": "sources/wrong", "githubRepo": {"owner": "another", "repo": "project"}}],
         "nextPageToken": "z/?+"},
        {"sources": [{"name": "sources/abc", "githubRepo": {"owner": "Example", "repo": "Project"}}]},
        {**SOURCE, "name": "sources/abc"},
        {"id": "abc123", "state": "QUEUED", "url": "https://bad.invalid/"},
    ])
    result = submit("jules", request)
    assert request.call_args_list == [
        call("GET", JULES + "/sources?pageSize=100"),
        call("GET", JULES + "/sources?pageSize=100&pageToken=z%2F%3F%2B"),
        call("GET", JULES + "/sources/abc"),
        call("POST", JULES + "/sessions", {
            "prompt": "Review this project",
            "sourceContext": {
                "source": "sources/abc", "githubRepoContext": {"startingBranch": "feature/test"},
            },
            "requirePlanApproval": True, "automationMode": "AUTOMATION_MODE_UNSPECIFIED",
        }),
    ]
    assert "Review the plan" in result and "https://jules.google.com/session/abc123" in result
    assert "bad.invalid" not in result


def test_jules_source_rejection_never_submits():
    for source in ({**SOURCE, "name": "sources/../sessions"},
                   {**SOURCE, "name": "sources/github/example/wrong"},
                   {**SOURCE, "githubRepo": {**SOURCE["githubRepo"], "branches": []}},
                   {**SOURCE, "githubRepo": {**SOURCE["githubRepo"], "repo": "other"}}):
        request = Mock(return_value={"sources": [source]})
        with pytest.raises(ValueError):
            submit("jules", request)
        assert request.call_args_list == [call("GET", JULES + "/sources?pageSize=100")]
    request = Mock(return_value={"nextPageToken": "again"})
    with pytest.raises(ValueError, match="pagination"):
        submit("jules", request)
    assert request.call_count == 2


def test_stop_before_submission_and_invalid_providers_do_not_post():
    cancel = threading.Event()
    request = Mock(return_value={"sources": [SOURCE]})
    with pytest.raises(ValueError, match="cancelled"):
        submit("jules", request, cancel=cancel, emit=lambda _: cancel.set())
    request.assert_called_once_with("GET", JULES + "/sources?pageSize=100")
    request.reset_mock()
    with pytest.raises(ValueError, match="cancelled"):
        submit("copilot-cloud", request, cancel=cancel)
    with pytest.raises(ValueError, match="Unknown"):
        submit("bad", request)
    request.assert_not_called()


def test_unknown_post_outcome_is_never_retried():
    for error in (TimeoutError("private"), ValueError("private"), {"id": "../../private"},
                  {"state": "failed", "id": "ab-123"}, {}, []):
        request = Mock(side_effect=[error])
        with pytest.raises(ValueError) as exc:
            submit("copilot-cloud", request)
        assert request.call_count == 1 and "private" not in str(exc.value)


@pytest.mark.parametrize("provider,host,header,auth,replies", [
    ("copilot-cloud", "api.github.com", "Authorization", "Bearer mock-key", [{"id": "t1"}]),
    ("jules", "jules.googleapis.com", "x-goog-api-key", "mock-key",
     [{"sources": [SOURCE]}, {"id": "s1"}]),
])
def test_transport_scopes_keys_to_provider(monkeypatch, provider, host, header, auth, replies):
    factory = Mock()
    responses = []
    for item in replies:
        response = Mock(status=200)
        response.read.return_value = json.dumps(item).encode()
        responses.append(nullcontext(response))
    factory.return_value.getresponse.side_effect = responses
    monkeypatch.setattr(remote.client, "HTTPSConnection", factory)
    cancel = Mock()
    cancel.is_set.return_value = False
    result = remote.execute({"provider": provider, "model": TARGET}, "Inspect", "mock-key",
                            cancel, Mock(), {"test": False}, {})
    assert "Submitted" in result and "mock-key" not in result
    assert len(factory.call_args_list) == len(replies)
    assert all(c.args[0] == host for c in factory.call_args_list)
    for c in factory.return_value.request.call_args_list:
        assert c.kwargs["headers"][header] == auth
        assert b"mock-key" not in (c.kwargs["body"] or b"")
        assert "mock-key" not in c.args[1]
