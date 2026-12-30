"""Capture live office and diff views with two offline local inventory commands.

Use after npm run build on Windows. No vendor tools, pasted responses, existing
workspaces or credentials. The commands themselves count the source files,
write Markdown in separate worktrees and run the example's actual tests.
"""
import argparse
import ast
from collections import deque
from io import BytesIO
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

TASK = "Document the Python sources in INVENTORY.md and run the project tests."


def inventory(style, prompt):
    if prompt == "Reply with exactly: OK":
        print("OK")
        return
    if prompt != TASK or style not in ("lines", "symbols"):
        raise ValueError("Expected the source inventory task")
    files = sorted(Path.cwd().glob("*.py"))
    lines = ["# Python source inventory", ""]
    for path in files:
        source = path.read_text(encoding="utf-8")
        if style == "lines":
            detail = f"{len(source.splitlines())} lines"
        else:
            detail = ", ".join(n.name for n in ast.parse(source).body
                               if isinstance(n, (ast.FunctionDef, ast.ClassDef))) or "No definitions"
        lines.append(f"- {path.name} · {detail}")
    with open("INVENTORY.md", "x", encoding="utf-8") as out:
        out.write("\n".join(lines) + "\n")
    print(f"Indexed {len(files)} Python files by {style}. Running pytest.", flush=True)
    subprocess.run([sys.executable, "-m", "pytest", "-q"], check=True, timeout=90)
    print(f"Created INVENTORY.md with {style} for {len(files)} source files.")


def record(root, out):
    from demo import seed, browser_view, capture, run_step
    from engine import agents, projects
    from engine.service import Service
    from playwright.sync_api import sync_playwright
    from PIL import Image

    repo = seed(root, working=True)
    queue = deque()
    service = Service(root / "workspace", lambda n, d: queue.append(d) if n == "pty.start" else None)
    service.project_add(str(repo))
    service.save({"brainTier": "rules", "brainSetup": True, "concurrency": 2})
    # This disposable workspace contains only the two local commands.
    old = os.environ.copy()
    try:
        os.environ["PATH"] = str(Path(agents.locate("git")).parent)
        for name in ["APPDATA", "LOCALAPPDATA", "USERPROFILE", "HOME", "PROGRAMFILES"]:
            os.environ[name] = str(root)
        service.discover()
    finally:
        os.environ.update(old)
    for label, style in (("Line Counter", "lines"), ("Symbol Index", "symbols")):
        template = f'"{sys.executable}" -X utf8 "{Path(__file__).resolve()}" --inventory {style} {{prompt}}'
        agent = service.save_agent({"name": label, "template": template})
        result = service.call("agent.test", {"id": agent["id"]})
        run_step(service, queue)
        if service.run(result["id"])["status"] != "succeeded":
            raise RuntimeError("Local inventory command failed its health check")

    jobs = []
    frames = []
    docs = out.resolve()
    docs.mkdir(exist_ok=True, parents=True)
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="msedge", headless=True,
                                     args=["--enable-unsafe-swiftshader"])
        try:
            page = browser_view(browser, service)
            page.wait_for_selector(".scene canvas", timeout=50000)
            page.wait_for_timeout(1800)
            png = capture(page, frames, 1200)
            (docs / "building.png").write_bytes(png)
            request = {"project": str(repo), "prompt": "@all " + TASK}
            plan = service.chat(request)
            assert plan["kind"] == "plan"
            group = service.chat(dict(request, planToken=plan["token"], parallel=True))
            assert len(queue) == len(group["runs"]) == 2
            for spec in queue:
                log = Path(spec["log"]).open("xb")
                env = agents.cli_environment() | spec["env"]
                process = subprocess.Popen(spec["argv"], cwd=spec["cwd"], env=env,
                                           stdin=subprocess.DEVNULL, stderr=subprocess.STDOUT,
                                           stdout=log, creationflags=subprocess.CREATE_NO_WINDOW)
                jobs.append((process, spec, log))
            page.evaluate("window.refreshFromDisk()")
            page.locator(".task-strip button").first.wait_for()
            for _ in range(7):
                page.wait_for_timeout(110)
                png = capture(page, frames, 170)
            (docs / "workspace.png").write_bytes(png)
            page.locator(".floor-row").get_by_role("button", name="Software engineering").click()
            page.locator(".zones").first.wait_for()
            page.wait_for_timeout(1350)
            capture(page, frames, 850)
            page.get_by_role("button", name="Interior", exact=True).click()
            page.wait_for_timeout(900)
            (docs / "interior.png").write_bytes(capture(page, frames, 1400))
            page.locator(".nameplate").filter(has_text="Line Counter").first.click()
            page.get_by_role("dialog").wait_for()
            page.wait_for_timeout(750)
            capture(page, frames, 1400)
            page.keyboard.press("Escape")
            page.get_by_role("button", name="Exit building").click()
            for process, spec, log in jobs:
                code = process.wait(timeout=110)
                log.close()
                service.call("pty.exit", dict(id=spec["id"], code=code, attempt=spec["attempt"]))
                report = service.get_report(spec["id"])
                if code or report["files"] != ["INVENTORY.md"] or "passed" not in report["summary"] + report["tests"]:
                    raise ValueError("Unexpected inventory or test result " + str(report)[:650])
            if projects.git(repo, "status", "--porcelain"):
                raise ValueError("The source repository changed")
            page.evaluate("window.refreshFromDisk()")
            page.locator(".task-strip button").first.wait_for(state="detached")
            capture(page, frames, 1550)
            page.get_by_role("navigation").get_by_role("button", name="Reports").click()
            boxes = page.locator(".compare-box")
            boxes.nth(1).wait_for()
            boxes.first.check()
            boxes.nth(1).check()
            page.get_by_role("button", name="Compare (2)").click()
            page.locator(".review-column pre.diff").nth(1).wait_for()
            (docs / "compare.png").write_bytes(capture(page, frames, 2600))
            gif = BytesIO()
            images = [img.resize((1080, 705), Image.Resampling.LANCZOS) for img, _ in frames]
            images[0].save(gif, format="GIF", save_all=True, append_images=images[1:],
                           duration=[ms for _, ms in frames], loop=0)
            (docs / "demo.gif").write_bytes(gif.getvalue())
            print(f"Saved {len(images)} frames. Both isolated inventory commands and their tests passed.")
        finally:
            for process, _, log in jobs:
                if process.poll() is None:
                    process.wait(timeout=110)
                log.close()
            browser.close()
            service.local.close()
            service.db.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inventory", nargs=2)
    parser.add_argument("--scratch", type=Path)
    parser.add_argument("--out", default=Path("docs"), type=Path)
    args = parser.parse_args()
    if args.inventory:
        inventory(*args.inventory)
    else:
        if not args.scratch or args.scratch.resolve().is_relative_to(Path.home()):
            parser.error("Choose a --scratch directory outside your home folder")
        with TemporaryDirectory(dir=args.scratch.resolve(), prefix="office-") as tmp:
            record(Path(tmp), args.out)
