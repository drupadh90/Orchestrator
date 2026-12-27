"""No external endpoint is contacted by these file-proposal tests."""
import json
from pathlib import Path
from queue import Queue

import pytest

from engine import edits, projects, remote
from engine.service import Service


@pytest.fixture
def workspace(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    projects.git(project, "init", "-q", "-b", "main")
    (project / "seed.txt").write_text("base")
    projects.git(project, "add", "seed.txt")
    projects.git(project, "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                 "commit", "-qm", "Initial", "--no-gpg-sign")
    return project


def test_proposals_use_standard_queue_and_review(tmp_path, workspace, monkeypatch):
    root = tmp_path / "app"
    folder = root / "adapters"
    folder.mkdir(parents=True)
    manifest = dict(id="writer", name="Test writer", aliases=[], kind="api",
                    detect="", version=[], installUrl="https://example.org", install=[],
                    auth="none", template="", stream="plain", extract="response", cancel="disconnect",
                    endpoint="http://localhost:4321/v1", model="sample", capabilities=["edit-files", "reports"],
                    source="https://example.org", checked="2026-12-27", status="untested", notes="test")
    (folder / "writer.json").write_text(json.dumps(manifest))
    inbox = Queue()
    worker = Service(root, lambda *_: None, inbox.put)
    selected = worker.project_add(str(workspace))["path"]
    assert "edit-files" in worker.agent("writer")["capabilities"]

    def respond(agent, prompt, *args):
        if prompt == "Reply with exactly: OK":
            return "OK"
        assert "complete UTF-8" in prompt
        return json.dumps(dict(summary="Changed seed", files=[
            dict(path="seed.txt", content="proposed"), dict(path="folder/example.txt", content="hello")
        ]))

    monkeypatch.setattr(remote, "execute", respond)
    worker.call("agent.test", {"id": "writer"})
    inbox.get(timeout=5)()
    assert worker.agent("writer")["connected"]
    with pytest.raises(ValueError):
        worker.save({"conductor": "writer"})
    task = dict(project=selected, prompt="@writer update seed")
    review = worker.chat(task)
    assert review["kind"] == "remote"
    run = worker.chat(task | {"remoteToken": review["token"]})["runs"][0]
    inbox.get(timeout=5)()
    report = worker.get_report(run["id"])
    assert report["status"] == "succeeded", report
    assert "Changed seed" in report["summary"]
    assert set(report["files"]) == {"seed.txt", "folder/example.txt"}
    assert "+proposed" in worker.diff(run["id"])["diff"]
    assert (workspace / "seed.txt").read_text() == "base"
    assert not (workspace / "folder").exists()
    plain = tmp_path / "plain"
    plain.mkdir()
    with pytest.raises(ValueError, match="isolated"):
        worker.chat(task | {"project": worker.project_add(str(plain))["path"], "confirmInPlace": True})


def test_refuse_unsafe_paths_before_writing(tmp_path, workspace):
    run = dict(id="case", project=str(workspace), agent="writer", taskId="case")
    run.update(projects.isolate(tmp_path, run))
    for path in ("../file", "/absolute", "C:/file", ".git/config", "link\\tmp", "nul.txt",
                 "x:y", "dir/.gitignore", "seed.TXT", "bad./file", "seed.txt/nested"):
        files = [dict(path="seed.txt", content="change"), dict(path=path, content="unsafe")]
        with pytest.raises(ValueError):
            edits.apply(tmp_path, run, json.dumps(dict(summary="Test", files=files)))
        assert (Path(run["cwd"]) / "seed.txt").read_text() == "base"
    with pytest.raises(ValueError):
        edits.apply(tmp_path, run | {"inPlace": True}, "{}")
