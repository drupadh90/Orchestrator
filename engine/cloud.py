"""Submit approved cloud tasks. The queue owns credentials and confirmation.

GitHub's Agent Tasks API and Jules sessions return submission receipts. Never
infer completion, follow a response URL or replay a POST after a lost reply.
"""
import re
from urllib.parse import urlencode

_GITHUB = "https://api.github.com/agents/repos"
_JULES = "https://jules.googleapis.com/v1alpha"
_TARGET = re.compile(
    r"([A-Za-z0-9](?:[A-Za-z0-9_-]{0,37}[A-Za-z0-9])?)/"
    r"([A-Za-z0-9_.-]{1,100})@([A-Za-z0-9_][A-Za-z0-9_./+-]{0,239})"
)
_RECEIPT = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}")


def target(model):
    """Accept a conservative subset of GitHub repo and unqualified branch names."""
    match = _TARGET.fullmatch(model) if isinstance(model, str) else None
    if not match:
        raise ValueError("Enter a GitHub target as owner/repository@branch")
    owner, repo, branch = match.groups()
    if (repo in (".", "..") or ".." in branch or branch == "HEAD"
            or branch.startswith("refs/") or any(
                not piece or piece.startswith(".") or piece.endswith((".", ".lock"))
                for piece in branch.split("/")
            )):
        raise ValueError("Use a repository name and a valid short branch name")
    return owner, repo, branch


def _check(cancel):
    if cancel.is_set():
        raise ValueError("Cloud request cancelled")


def _matches(source, owner, repo):
    gh = source.get("githubRepo") if isinstance(source, dict) else None
    return (isinstance(gh, dict) and str(gh.get("owner", "")).lower() == owner.lower()
            and str(gh.get("repo", "")).lower() == repo.lower())


def _source(owner, repo, branch, request, cancel):
    """Use the provider's source name, never infer it by concatenating slugs."""
    query = {"pageSize": 100}
    seen = set()
    for _ in range(20):
        _check(cancel)
        page = request("GET", f"{_JULES}/sources?{urlencode(query)}")
        if not isinstance(page, dict) or not isinstance(page.get("sources", []), list):
            raise ValueError("Unexpected Jules source list")
        for source in page.get("sources", []):
            if not _matches(source, owner, repo):
                continue
            name = source.get("name")
            # The reference examples use opaque IDs. The official Jules action
            # also uses the sources/github/owner/repo form.
            if not isinstance(name, str) or not (
                re.fullmatch(r"sources/[A-Za-z0-9_-][A-Za-z0-9_.-]{0,200}", name)
                or name.lower() == f"sources/github/{owner}/{repo}".lower()
            ):
                raise ValueError("Unexpected Jules source identifier")
            gh = source["githubRepo"]
            if "branches" not in gh:
                _check(cancel)
                details = request("GET", f"{_JULES}/{name}")
                if not _matches(details, owner, repo) or details.get("name") != name:
                    raise ValueError("Jules returned a different source")
                gh = details["githubRepo"]
            branches = gh.get("branches", [])
            if not isinstance(branches, list) or not any(
                isinstance(item, dict) and item.get("displayName") == branch
                for item in [gh.get("defaultBranch"), *branches]
            ):
                raise ValueError("Branch not listed for this Jules source")
            return name
        token = page.get("nextPageToken")
        if not token:
            raise ValueError("Connect the GitHub repository in Jules first")
        if not isinstance(token, str) or len(token) > 2048 or token in seen:
            raise ValueError("Unexpected Jules source pagination")
        seen.add(token)
        query["pageToken"] = token
    raise ValueError("Jules source search exceeded 20 pages")


def execute(provider, model, prompt, cancel, emit, request, test=False):
    owner, repo, branch = target(model)
    _check(cancel)
    if provider not in ("copilot-cloud", "jules"):
        raise ValueError("Unknown cloud agent")
    if not test and (not isinstance(prompt, str) or not prompt.strip()):
        raise ValueError("Enter a task for the cloud agent")
    if provider == "copilot-cloud":
        url = f"{_GITHUB}/{owner}/{repo}/tasks"
        if test:
            data = request("GET", url + "?per_page=1")
            _check(cancel)
            if not isinstance(data, dict) or not isinstance(data.get("tasks"), list):
                raise ValueError("Unexpected Copilot task list")
            return "OK"
        body = {"prompt": prompt, "base_ref": branch, "create_pull_request": False}
        label = "GitHub Copilot"
        link = f"https://github.com/{owner}/{repo}/copilot/tasks/"
    else:
        source = _source(owner, repo, branch, request, cancel)
        _check(cancel)
        if test:
            return "OK"
        url = f"{_JULES}/sessions"
        body = {
            "prompt": prompt,
            "sourceContext": {"source": source, "githubRepoContext": {"startingBranch": branch}},
            "requirePlanApproval": True,
            "automationMode": "AUTOMATION_MODE_UNSPECIFIED",
        }
        label = "Jules"
        link = "https://jules.google.com/session/"

    emit(f"Submitting to {label} for {model}. Stopping locally will not cancel remote work.\n")
    _check(cancel)
    try:
        receipt = request("POST", url, body)
    except (OSError, ValueError) as exc:
        raise ValueError(f"No confirmed {label} receipt. Check the provider before retrying.") from exc
    identifier = receipt.get("id") if isinstance(receipt, dict) else None
    if (not isinstance(identifier, str) or not _RECEIPT.fullmatch(identifier)
            or receipt.get("error")):
        raise ValueError(f"Invalid {label} receipt. Check the provider before retrying.")
    if str(receipt.get("state")).lower() in ("failed", "cancelled", "timed_out"):
        raise ValueError(f"{label} reported a failed or stopped task. See {link}{identifier}")
    approval = " Review the plan in Jules." if provider == "jules" else ""
    return (f"Submitted to {label} for {model}. Completion has not been verified."
            f"{approval}\n{link}{identifier}")
