"""Record a real comparison in the compiled Preact client against a disposable Python workspace.

No demo data is substituted for an agent response. The browser can read only
bootstrap and diff. Calls to real agents need the operator's terminal consent.
"""
import argparse
from collections import deque
from io import BytesIO
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from engine import agents, projects
from engine.config import SENSITIVE
from engine.service import Service

TASK = ("@all Update bounds.py to clamp scores to the inclusive range 0 to 100. "
        "Change only bounds.py, run pytest and briefly explain your approach.")
TESTS = """from bounds import clamp


def test_range():
    for value, expected in [(-4, 0), (0, 0), (25, 25), (67.5, 67.5), (100, 100), (109, 100)]:
        assert clamp(value) == expected
"""


def seed(base, *, working=False):
    repo = base / "Scorecard"
    repo.mkdir()
    projects.git(repo, "init", "-b", "main")
    body = "min(100, max(0, score))" if working else "score"
    (repo / "bounds.py").write_text(f"def clamp(score):\n    return {body}\n", encoding="utf-8")
    (repo / "test_bounds.py").write_text(TESTS, encoding="utf-8")
    (repo / ".gitignore").write_text(".pytest_cache/\n__pycache__/\n", encoding="utf-8")
    projects.git(repo, "add", ".")
    projects.git(repo, "-c", "user.name=Demo", "-c", "user.email=demo@example.invalid",
                 "commit", "--no-gpg-sign", "-m", "Define score boundaries")
    return repo


def consent(request):
    print(request)
    if input("Type APPROVE to proceed: ").strip() != "APPROVE":
        raise SystemExit("Cancelled.")


def run_step(service, pending):
    """Consume the engine's actual launch spec. No prompt is ever passed to a shell."""
    from engine.protocols import _windows_job

    if not pending:
        raise RuntimeError("No approved process ready. Check installation and sign-in.")
    spec = pending.popleft()
    env = agents.cli_environment(tool=Path(spec["argv"][0]).stem.lower())
    with Path(spec["log"]).open("xb") as log:
        with subprocess.Popen(spec["argv"], cwd=spec["cwd"], env=env | spec["env"],
                              stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                              creationflags=subprocess.CREATE_NO_WINDOW) as process:
            close_job = None
            try:
                close_job = _windows_job(process)
                code = process.wait(timeout=240)
            finally:
                if close_job:
                    close_job()
                if process.poll() is None:
                    process.kill()
    service.call("pty.exit", {"id": spec["id"], "code": code})


def browser_view(browser, service):
    """Render the product bundle, with a read-only IPC transport to the real engine."""
    dist = (ROOT / "dist").resolve()
    app = json.loads((ROOT / "src-tauri/tauri.conf.json").read_bytes())
    version = json.loads((ROOT / "package.json").read_bytes())["version"]
    page = browser.new_page(viewport={"width": 1440, "height": 940}, service_workers="block")

    def read(command, arguments):
        if command == "plugin:app|version":
            return version
        if command == "plugin:app|name":
            return app["productName"]
        if command == "rpc" and arguments["method"] in {"bootstrap", "report.diff", "reports.page", "run.log"}:
            return service.call(arguments["method"], arguments.get("params", {}))
        raise ValueError("Read-only demo viewer")

    def resource(route):
        url = urlsplit(route.request.url)
        if url.netloc != "capture.invalid" or url.scheme != "https":
            return route.abort()
        target = (dist / (url.path.lstrip("/") or "index.html")).resolve()
        if not target.is_relative_to(dist) or not target.is_file():
            return route.abort()
        return route.fulfill(path=target)

    page.route("**/*", resource)
    page.expose_function("readWorkspace", read)
    # Page reloads pick up real changes. No synthetic state or stats events.
    page.add_init_script("""
        let sequence = 0
        const callbacks = new Map(), names = new Map()
        window.refreshFromDisk = () => {
          for (const [id,name] of names) if(name === 'changed') callbacks.get(id)?.({event:name,payload:{}})
        }
        window.__TAURI_INTERNALS__ = {
          transformCallback: cb => {callbacks.set(++sequence,cb);return sequence},
          unregisterCallback: id => callbacks.delete(id),
          invoke: async (cmd, params = {}) => {
            if(cmd==='plugin:event|listen'){names.set(params.handler,params.event);return params.handler}
            if(cmd==='plugin:event|unlisten'){names.delete(params.eventId);return}
            if(cmd==='window_idle')return
            return window.readWorkspace(cmd, params)
          }
        }
        window.__TAURI_EVENT_PLUGIN_INTERNALS__ = {unregisterListener: () => {}}
    """)
    page.goto("https://capture.invalid/")
    page.locator("textarea.composer, .composer textarea").first.wait_for()
    return page


def capture(page, frames, hold):
    from PIL import Image

    page.evaluate("document.fonts.ready.then(() => true)")
    visible = page.locator("body").inner_text()
    if SENSITIVE.search(visible) or str(Path.home()).lower() in visible.lower():
        raise RuntimeError("Possible credential or private path on screen. No capture saved.")
    raw = page.screenshot(animations="disabled")
    frames.append((Image.open(BytesIO(raw)).convert("RGB"), hold))
    return raw


def record(browser, service, pending, repo, names):
    page = browser_view(browser, service)
    frames = []
    capture(page, frames, 700)
    page.get_by_label("Task", exact=True).fill(TASK)
    capture(page, frames, 1600)
    args = {"project": str(repo), "prompt": TASK}
    plan = service.call("chat", args)
    if plan["kind"] != "plan" or "pytest" not in plan["text"]:
        raise RuntimeError("Expected a reviewed plan with independent tests")
    consent(plan["text"] + "\nThe checks run code from the new worktrees.")
    group = service.call("chat", dict(args, planToken=plan["token"]))
    if group["kind"] != "runs" or {r["agent"] for r in group["runs"]} != set(names):
        raise RuntimeError("Unexpected assignment")
    for _ in range(5):
        page.reload()
        page.locator(".chat-message").first.wait_for()
        capture(page, frames, 1200)
        if not pending:
            break
        run_step(service, pending)
    if pending or service.list_runs(active=True):
        raise RuntimeError("Runs are still active")
    for original in group["runs"]:
        run = service.run(original["id"])
        report = service.get_report(run["id"])
        if (run["status"] != "succeeded" or report["files"] != ["bounds.py"]
                or "PASS test: python -m pytest" not in report["tests"]
                or (Path(run["cwd"]) / "test_bounds.py").read_text(encoding="utf-8") != TESTS
                or not service.diff(run["id"])["diff"]):
            raise RuntimeError(f"@{run['agent']} did not produce a verified isolated change. No capture saved.")
    if projects.git(repo, "status", "--porcelain"):
        raise RuntimeError("The original seed changed")
    service.call("chat", dict(args, prompt="Summarise all reports"))
    page.reload()
    page.locator(".chat-message").last.wait_for()
    capture(page, frames, 2200)
    page.get_by_role("navigation").get_by_role("button", name=re.compile("^Reports")).click()
    boxes = page.locator(".compare-box")
    boxes.nth(1).wait_for()
    boxes.first.check()
    boxes.nth(1).check()
    capture(page, frames, 1200)
    page.get_by_role("button", name=re.compile(r"^Compare \(")).click()
    page.locator(".review-column pre.diff").nth(1).wait_for()
    png = capture(page, frames, 4000)
    output = BytesIO()
    frames[0][0].save(output, format="GIF", save_all=True, append_images=[image for image, _ in frames[1:]],
                      duration=[ms for _, ms in frames], loop=0)
    for filename, data in (("compare.png", png), ("demo.gif", output.getvalue())):
        (ROOT / "docs" / filename).write_bytes(data)
        print("Saved", filename)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--agents", nargs=2, required=True)
    parser.add_argument("--scratch", type=Path, required=True)
    parser.add_argument("--preflight", action="store_true")
    args = parser.parse_args()
    if len(set(args.agents)) != 2:
        parser.error("Choose two different CLIs")
    for key in args.agents:
        item = agents.BUILTINS.get(key, {})
        if key not in agents.CATALOG or "edit-files" not in item["capabilities"] or item.get("register"):
            parser.error("Use two built-in, direct, file-editing CLIs with no server registration")
    scratch = args.scratch.resolve()
    if not args.preflight and scratch.is_relative_to(Path.home()):
        parser.error("Choose a private, writable scratch directory with no account names in the path")
    scratch.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=scratch, prefix="comparison-") as tmp:
        root = Path(tmp)
        repo = seed(root)
        pending = deque()
        service = Service(root / "workspace", lambda name, data: pending.append(data) if name == "pty.start" else None)
        try:
            service.project_add(str(repo))
            service.save({"brainTier": "rules", "brainSetup": True, "maxIterations": 1, "maxPaidRuns": 2})
            if args.preflight:
                print("Git seed and isolated engine ready. Live calls and capture skipped.")
                for key in args.agents:
                    print(key, agents.locate(agents.BUILTINS[key]["detect"]) or "not installed")
                return
            if os.name != "nt":
                parser.error("The capture transport requires Windows")
            from playwright.sync_api import sync_playwright
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(channel="msedge", headless=True)
                try:
                    service.call("bootstrap", {"rescan": True})
                    for key in args.agents:
                        agent = service.agent(key)
                        if agent["status"] != "detected":
                            raise RuntimeError(f"Install and sign into {key}, then retry. Status: {agent['status']}")
                        print(key, agent["path"], agent["version"])
                    consent("Run one paid or quota-consuming connection check per CLI on disposable data?")
                    for key in args.agents:
                        service.call("agent.test", {"id": key})
                        run_step(service, pending)
                        if not service.agent(key)["connected"]:
                            raise RuntimeError(f"Connection failed for @{key}. Verify access in its own CLI.")
                    record(browser, service, pending, repo, args.agents)
                finally:
                    browser.close()
        finally:
            service.local.close()
            service.db.close()


if __name__ == "__main__":
    main()
