"""Exercise the real compatible-local connection and report path on an isolated Windows runner."""
from pathlib import Path
from queue import Queue
import os
import socket
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from engine.brainassets import RUNTIME, TIERS, fetch
from engine.localbrain import _runtime
from engine.service import Service


def exercise(root, server, endpoint):
    service = Service(root / "workspace", lambda *_: None)
    try:
        project = root / "empty-project"
        project.mkdir()
        registered = service.project_add(str(project))
        profile = {"provider": "compatible-local", "model": endpoint}
        deadline = time.monotonic() + 120
        while True:
            if server.poll() is not None:
                raise RuntimeError(f"Server exited with code {server.returncode}")
            try:
                models = service.call("agent.plan", dict(profile, action="model-list"))["models"]
                break
            except ValueError:
                if time.monotonic() >= deadline:
                    raise
                time.sleep(1)
        if "qwen-local" not in models:
            raise RuntimeError("Local model missing from the catalog")
        print("Fetched the live model catalog.")
        profile["model"] += " | qwen-local"
        check = service.call("agent.plan", dict(profile, action="model-test", confirmed=True))
        print("Preview", check["message"])
        agent = service.call("agent.save", dict(profile, type="api", name="Runner"))
        assert not agent["connected"]
        callbacks = Queue()
        service.call("agent.plan", dict(id=agent["id"], action="confirm-preview", token=check["token"]))
        assert service.agent(agent["id"])["connected"]
        service.post = callbacks.put
        test = service.call("agent.test", {"id": agent["id"]})
        deadline = time.monotonic() + 120
        while service.list_runs(active=True):
            callbacks.get(timeout=max(.1, deadline - time.monotonic()))()
            if time.monotonic() >= deadline:
                raise TimeoutError("Connection check timed out")
        if service.run(test["id"])["status"] != "succeeded" or not service.agent(agent["id"])["connected"]:
            raise RuntimeError("The saved model did not pass Connect / Test")
        print("Saved profile connected with an exact OK response.")
        request = dict(project=registered["path"], prompt="@runner Name the capital of France. Reply with just the city.")
        if service.call("chat", request)["kind"] != "confirm":
            raise RuntimeError("Missing in-place review")
        result = service.call("chat", dict(request, confirmInPlace=True))
        run, = result["runs"]
        deadline = time.monotonic() + 120
        while service.list_runs(active=True):
            callbacks.get(timeout=max(.1, deadline - time.monotonic()))()
            if time.monotonic() >= deadline:
                raise TimeoutError("Model task timed out")
        report = service.get_report(run["id"])
        summary = service.call("reports.summary", {})
        if (report["status"] != "succeeded" or "Paris" not in report["summary"]
                or "Paris" not in summary or any(project.iterdir())):
            raise RuntimeError("The live answer did not reach the report and digest or the workspace changed")
        print("Task", run["id"], "succeeded. Paris appeared in the real reply, report and digest.")
    finally:
        service.local.close()
        service.db.close()


def main():
    if os.environ.get("GITHUB_ACTIONS") != "true" or os.name != "nt":
        raise SystemExit("Run only in the Windows provider trial workflow.")
    with tempfile.TemporaryDirectory(prefix="provider-trial-", ignore_cleanup_errors=True) as directory:
        root = Path(directory)
        folder = root / "verified"
        model = TIERS["balanced"]
        for asset in (RUNTIME, model):
            fetch(folder, asset, lambda _: None, lambda: None)
            print("Verified", asset["file"], asset["size"])
        runtime = _runtime(folder, lambda: None)
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        # This disposable runner has no accounts. Test the same keyless loopback
        # API an external local model exposes, separate from the private planner.
        command = [str(runtime / "llama-server.exe"), "--host", "127.0.0.1", "--port", str(port),
                   "--model", str(folder / model["file"]), "--alias", "qwen-local", "--offline",
                   "--no-webui", "--ctx-size", "3072", "--parallel", "1", "--threads", "2",
                   "--reasoning", "off", "--temp", "0", "--n-predict", "80"]
        env = {key: os.environ[key] for key in ("SYSTEMROOT", "WINDIR", "TEMP", "TMP", "USERPROFILE")}
        with subprocess.Popen(command, cwd=runtime, env=env, stdin=subprocess.DEVNULL,
                              stdout=subprocess.DEVNULL) as server:
            try:
                exercise(root, server, f"http://127.0.0.1:{port}/v1")
            finally:
                if server.poll() is None:
                    server.terminate()


if __name__ == "__main__":
    main()
