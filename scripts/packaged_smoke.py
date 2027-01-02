"""Exercise a built Windows WebView2 with Playwright or Windows UI Automation.

Use --uia for native buttons or install Playwright for CDP. Supply the path to
an installed orchestrator.exe or a portable build. This test uses a new TEMP,
WebView2 user-data folder, workspace, and disposable non-Git project. It never
approves an install, submits a key, sends paid work or opens the microphone.

See https://playwright.dev/python/docs/webview2 for the WebView2 CDP transport.
"""
import argparse
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import uuid



def environment(folder, port):
    git = shutil.which("git.exe")
    if not git and port:
        raise RuntimeError("Git is needed for the disposable test project")
    # Keep the user's CLIs and configuration out of the test. The test talks
    # only to WebView2 inside the child app via its private ephemeral port.
    env = {k: v for k, v in os.environ.items() if k.upper() in {
        "SYSTEMROOT", "WINDIR", "SYSTEMDRIVE", "COMSPEC", "PROGRAMDATA",
        "PROGRAMFILES", "PROGRAMW6432", "PROGRAMFILES(X86)", "COMMONPROGRAMFILES",
        "COMMONPROGRAMFILES(X86)", "OS", "USERNAME", "COMPUTERNAME", "USERDOMAIN",
        "PATHEXT", "PROCESSOR_ARCHITECTURE", "NUMBER_OF_PROCESSORS",
    }}
    home = folder / "profile"
    home.mkdir()
    roaming = home / "roaming"
    local = home / "local"
    roaming.mkdir()
    local.mkdir()
    windows = Path(env["SYSTEMROOT"])
    tools = [Path(git).parent] if git else []
    env.update(TEMP=str(folder), TMP=str(folder), HOME=str(home), USERPROFILE=str(home),
               HOMEDRIVE=home.drive, HOMEPATH=str(home)[len(home.drive):],
               APPDATA=str(roaming), LOCALAPPDATA=str(local),
               PATH=os.pathsep.join(map(str, [*tools, windows / "System32", windows])),
               WEBVIEW2_USER_DATA_FOLDER=str(folder / "webview"),
               WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS=(
                   f"--remote-debugging-address=127.0.0.1 --remote-debugging-port={port}"
                   if port else "--force-renderer-accessibility"))
    return env


def connect(playwright, proc, port):
    # WebView2 may omit DevToolsActivePort even when remote debugging works.
    deadline = time.monotonic() + 24
    while proc.poll() is None and time.monotonic() < deadline:
        try:
            with socket.create_connection(("localhost", port), timeout=.3):
                pass
        except OSError:
            time.sleep(.15)
            continue
        browser = playwright.chromium.connect_over_cdp(f"http://localhost:{port}", timeout=15000)
        context = browser.contexts[0]
        page = context.pages[0] if context.pages else context.wait_for_event("page", timeout=15000)
        page.wait_for_url("http://tauri.localhost/**", timeout=20000)
        return page
    raise RuntimeError(f"WebView2 debugging endpoint unavailable (exit {proc.poll()}). Close any other Orchestrator window.")


def rpc(page, method, params, request_id=None):
    return page.evaluate("""([method, params, requestId]) => window.__TAURI_INTERNALS__.invoke(
        'rpc', {method, params, requestId})""", [method, params, request_id or str(uuid.uuid4())])


def exercise(page, root, captures):
    from playwright.sync_api import expect
    page.set_default_timeout(15000)
    expect.set_options(timeout=12000)
    app_errors = []
    page.on("pageerror", lambda error: app_errors.append(str(error)[:240]))
    clicks = []
    results = {"controls": clicks}

    def shot(name):
        if captures:
            page.screenshot(path=captures / (name + ".png"))

    def click(element, label):
        element.click()
        clicks.append(label)

    def button(name, scope=None):
        click((scope or page).get_by_role("button", name=name, exact=True), name)

    def nav(name):
        group = page.get_by_role("navigation", name="Workspace", exact=True)
        button(name, group)
        expect(group.get_by_role("button", name=name, exact=True)).to_have_attribute("aria-current", "page")

    def modal_close():
        button("Close", page.get_by_role("dialog"))
        expect(page.get_by_role("dialog")).to_have_count(0)

    dialog = page.get_by_role("dialog")
    expect(dialog).to_be_visible(timeout=50000)
    settings = rpc(page, "bootstrap", {})["settings"]
    workspace = Path(settings["dataDir"])
    if workspace.parent.resolve() != root.resolve() or not workspace.name.startswith("ui-smoke-"):
        raise RuntimeError("Refusing to change data outside the isolated smoke workspace")
    shot("setup")
    for tier in ("Low-end", "Balanced", "Performance", "Rules only"):
        radio = page.get_by_role("radio", name=tier, exact=True)
        if radio.is_enabled():
            click(radio, tier)
            expect(radio).to_be_checked()
    page.keyboard.press("Escape")
    expect(dialog).to_have_count(0)
    assert not rpc(page, "bootstrap", {})["settings"]["brainSetup"]
    page.reload()
    button("Skip", dialog)
    expect(dialog).to_have_count(0)
    nav("Agents")
    board = page.locator(".connect-board")
    expect(board).to_be_visible()
    button("Rescan PATH", board)
    expect(board.get_by_role("button", name="Rescan PATH")).to_be_enabled(timeout=50000)
    for number, title in enumerate(("Coding agents", "Bots", "API models", "Local models")):
        button(title, board)
        expect(board.locator(f"#connections-{number}")).to_be_focused()
    shot("connect")
    for bot in ("Grok Bot", "Claude Duet", "ChatGPT Dots", "Muse"):
        card = board.locator(".bot-grid article").filter(has=page.get_by_role("heading", name=bot, exact=True))
        expect(card).to_have_count(1)
        if bot in ("Grok Bot", "ChatGPT Dots"):
            expect(card.locator(".status")).to_have_text("Fixture-tested · live test pending")
        connect_button = card.get_by_role("button", name="Connect", exact=True)
        if connect_button.count():
            click(connect_button, bot)
            modal_close()
    for name in ("Custom agent", "API model", "+ Ollama", "+ Local endpoint"):
        button(name, board)
        modal_close()
    for summary in ("details.more-agents > summary", "details.connection-notes > summary"):
        row = board.locator(summary).first
        if row.count():
            click(row, summary)
            expect(row.locator("..")).to_have_attribute("open", "")
            click(row, summary + " close")
    button("Brain settings", board)
    expect(page.get_by_role("heading", name="Settings", exact=True)).to_be_visible()
    quality = page.get_by_label("Building quality")
    for value in ("Performance", "2D", "Balanced", "Auto", "Low"):
        quality.select_option(label=value)
        expect(quality).to_have_value(value)
    theme = page.get_by_role("group", name="Theme")
    for value in ("light", "dark"):
        click(theme.get_by_role("button", name=value), "Theme " + value)
        button("Save changes")
        expect(page.locator(".shell")).to_have_attribute("data-theme", value)
    expect(page.get_by_role("button", name="View releases")).to_be_enabled()
    shot("preferences")
    for name in ("Projects", "Runs", "History", "Reports"):
        nav(name)
        expect(page.get_by_role("heading", level=1, name=name, exact=True)).to_be_visible()
        if name == "History":
            search = page.get_by_label("Search all history")
            search.fill("disposable")
            expect(page.get_by_text("No matching runs", exact=True)).to_be_visible()
    for category in ("Archive", "Tests", "Tasks"):
        button(category)
    button("Summarise all reports")
    expect(dialog.locator(".chat-text")).not_to_be_empty()
    modal_close()
    click(page.locator("button[aria-keyshortcuts]"), "Commands")
    page.get_by_label("Search commands").fill("Chat")
    page.keyboard.press("Enter")
    expect(dialog).to_have_count(0)
    nav("Chat")
    button("Day lighting")
    button("Night lighting")
    folder = root / "sample project"
    folder.mkdir()
    # Seed the app through the actual native RPC, avoiding a platform file
    # picker. No IPC mock or fixture responses are used.
    rpc(page, "project.add", {"path": str(folder)})
    task = page.get_by_label("Task", exact=True)
    expect(task).to_be_enabled()
    task.fill("draft retained")
    task.press("Escape")
    nav("Projects")
    nav("Chat")
    expect(task).to_have_value("draft retained")
    task.fill("Summarize my reports")
    button("Send")
    expect(task).to_have_value("")
    expect(page.get_by_role("button", name="Call Orchestrator")).to_be_enabled()
    expect(page.get_by_role("alert")).to_have_count(0)
    shot("chat")
    results.update(building(page, button, click, shot))
    nav("Settings")
    # The team view must be disposed for a fair idle memory measurement.
    expect(page.locator(".scene canvas")).to_have_count(0)
    if app_errors:
        raise RuntimeError("WebView errors: " + repr(app_errors))
    results["clicks"] = len(clicks)
    results["activePage"] = "Settings"
    return results


def building(page, button, click, shot):
    from playwright.sync_api import expect
    building = page.locator(".building")
    canvas = building.locator("canvas")
    page.wait_for_selector(".scene canvas, .floors.fallback", timeout=35000)
    details = {"webgl": canvas.count() == 1}
    button("Add team", building)
    dialog = page.get_by_role("dialog")
    dialog.get_by_role("textbox").fill("Test team")
    button("Add team", dialog)
    button("Expand building", building)
    shot("building")
    for level in ("Research", "Software engineering", "Subagents", "Clippers",
                  "YouTube", "More teams", "Test team", "Main office"):
        button(level, building.locator(".floors"))
        expect(building.locator(".zones").first).to_contain_text(level)
        button("Interior", building)
        expect(building.get_by_role("button", name="Interior")).to_have_attribute("aria-pressed", "true")
        button("Plan", building)
        expect(building.get_by_role("button", name="Plan")).to_have_attribute("aria-pressed", "true")
        button("Building", building)
    button("Main office", building.locator(".floors"))
    button("Interior", building)
    if details["webgl"]:
        expect(canvas).to_be_visible()
        plate = building.locator(".nameplate").filter(has_text="Orchestrator")
        expect(plate).to_be_visible()
        shot("interior")
        click(plate, "Orchestrator seat")
        expect(page.get_by_label("Task", exact=True)).to_be_focused()
    button("Walkthrough", building)
    if details["webgl"]:
        sample = canvas.evaluate("""async (canvas) => {
            const before = Number(canvas.dataset.frames);
            const start = performance.now();
            await new Promise(resolve => setTimeout(resolve, 8000));
            return {
                frames: Number(canvas.dataset.frames) - before,
                seconds: (performance.now() - start) / 1000,
                quality: canvas.dataset.quality,
                reducedMotion: matchMedia('(prefers-reduced-motion: reduce)').matches
            };
        }""")
        if sample["frames"] is None:
            raise RuntimeError("Scene did not expose a frame count")
        sample["fps"] = None if sample["reducedMotion"] else round(sample["frames"] / sample["seconds"], 1)
        details["walkthrough"] = sample
        rpc(page, "bootstrap", {})
        details["openReading"] = page.locator("footer").inner_text()
        shot("tour")
    button("Pause tour", building)
    button("Exit building", building)
    return details


def verify_inventory(page, root, result, captures):
    """Native-only end-to-end check, from a real local process to a report."""
    from playwright.sync_api import expect
    folder = root / "sample project"
    initial = rpc(page, "bootstrap", {})
    workspace = Path(initial["settings"]["dataDir"])
    if (workspace.parent.resolve() != root.resolve() or not workspace.name.startswith("ui-smoke-")
            or Path(initial["settings"]["project"]).resolve() != folder.resolve()
            or folder.resolve().parent != root.resolve() or any(folder.iterdir())):
        raise RuntimeError("The disposable test directory is no longer isolated")
    probe = folder / "sample.txt"
    probe.write_bytes(b"The inventory utility should see this file.")
    tool = root / "inventory.py"
    tool.write_text(
        "import sys\nfrom pathlib import Path\n"
        "if sys.argv[1] == 'Reply with exactly: OK':\n"
        "    print('OK')\n"
        "elif sys.argv[1] == 'List file sizes':\n"
        "    for p in sorted(Path.cwd().iterdir()):\n"
        "        if p.is_file():\n"
        "            print(p.name, p.stat().st_size, 'bytes')\n"
        "else:\n"
        "    sys.exit(2)\n", encoding="utf-8")
    expected = f"sample.txt {probe.stat().st_size} bytes"
    clicks = result["controls"]

    def click(locator, label):
        locator.click()
        clicks.append(label)

    def button(label, scope=page):
        click(scope.get_by_role("button", name=label, exact=True), label)

    def nav(label):
        button(label, page.get_by_role("navigation", name="Workspace"))

    nav("Agents")
    button("Custom agent")
    modal = page.get_by_role("dialog")
    modal.get_by_label("Agent name").fill("Inventory")
    modal.locator("textarea").fill(f'"{Path(sys.executable)}" -I -S "{tool}" {{prompt}}')
    button("Add variable", modal)
    modal.get_by_label("Variable 1", exact=True).fill("CI")
    modal.get_by_label("Value 1", exact=True).fill("inventory-check")
    button("Save agent", modal)
    expect(modal).to_have_count(0)
    expect(page.get_by_role("heading", name="Inventory", exact=True)).to_be_visible()
    agent = next(a for a in rpc(page, "bootstrap", {})["agents"] if a["id"] == "inventory")
    assert agent["env"] == {} and Path(agent["path"]).samefile(sys.executable)
    # The temporary utility has no credentials. Start the test through the
    # real IPC to avoid clicking a native OS prompt or a third-party program.
    ticket = str(uuid.uuid4())
    check = rpc(page, "agent.test", {"id": agent["id"]}, ticket)
    retry = rpc(page, "agent.test", {"id": agent["id"]}, ticket)
    assert retry["id"] == check["id"]
    deadline = time.monotonic() + 25
    while time.monotonic() < deadline:
        current = rpc(page, "bootstrap", {})
        run = next(r for r in current["runs"] if r["id"] == check["id"])
        if run["status"] not in ("running", "queued"):
            if run["status"] != "succeeded":
                raise RuntimeError("Local utility failed its connection test. " + run["error"])
            break
        time.sleep(.25)
    else:
        raise TimeoutError("The disposable CLI connection check did not finish")
    nav("Chat")
    roster = page.locator(".roster .person").filter(has_text="Inventory")
    expect(roster).to_be_visible()
    button("@inventory", page.locator(".quick-picks"))
    task = page.get_by_label("Task", exact=True)
    expect(task).to_have_value("@inventory ")
    task.press_sequentially("List file sizes")
    button("Send")
    button("Cancel", modal)
    expect(task).to_have_value("@inventory List file sizes")
    button("Send")
    button("Run in place", modal)
    expect(page.locator(".chat-feed")).to_contain_text(expected, timeout=25000)
    latest = rpc(page, "bootstrap", {})
    assert [r["id"] for r in latest["runs"] if r["test"]] == [check["id"]]
    run = next(r for r in latest["runs"] if r["agent"] == "inventory" and not r["test"])
    assert run["status"] == "succeeded" and Path(run["cwd"]).samefile(folder)
    log = rpc(page, "run.log", {"id": run["id"], "window": True})
    assert log["text"].count(expected) == 1 and log["end"] > log["offset"]
    click(roster, "Inventory desk")
    expect(modal).to_contain_text(expected)
    if captures:
        page.screenshot(path=captures / "inventory-drawer.png")
    button("Open log", modal)
    expect(modal.get_by_label("Terminal output")).to_contain_text(expected)
    page.keyboard.press("Escape")
    expect(modal).to_have_count(0)
    button("Exit building", page.locator(".building"))
    nav("Runs")
    for name in ("Active", "Finished", "All"):
        button(name, page.get_by_role("group", name="Filter runs"))
    nav("Reports")
    report = page.locator("article.report").filter(has_text="List file sizes")
    click(report.locator("summary"), "Expand inventory report")
    expect(report.locator(".report-details")).to_contain_text(expected)
    button("Log", report)
    expect(modal.get_by_label("Terminal output")).to_contain_text(expected)
    button("Close", modal)
    button("Review diff", report)
    expect(modal.locator("pre.diff")).to_contain_text("In-place run")
    click(modal.locator('button[title="Reload diff"]'), "Reload diff")
    expect(modal.locator("pre.diff")).to_contain_text("In-place run")
    button("Close", modal)
    button("Summarise all reports")
    expect(modal.locator(".chat-text")).to_contain_text("inventory")
    button("Close", modal)
    nav("Settings")
    expect(page.locator(".scene canvas")).to_have_count(0)
    result.update(clicks=len(clicks), localUtility={"report": expected, "logBytes": log["end"]})


# UI Automation invokes supported accessible patterns within the test document
# only. It never sends global keystrokes, moves the mouse or opens the WebView
# debugging port. Keep the commands and selectors fixed, outside user input.
UIA_SCRIPT = r"""
$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
$ProgressPreference = "SilentlyContinue"
Add-Type -AssemblyName UIAutomationClient, UIAutomationTypes
$process = Get-Process -Id ([int]$env:SMOKE_PID)
$window = [Windows.Automation.AutomationElement]::FromHandle($process.MainWindowHandle)
$desc=[Windows.Automation.TreeScope]::Descendants
$doc=New-Object Windows.Automation.PropertyCondition([Windows.Automation.AutomationElement]::ControlTypeProperty,[Windows.Automation.ControlType]::Document)
$window=$window.FindFirst($desc,$doc)
if (!$window -or $window.Current.Name -ne "Orchestrator") { throw "No isolated Orchestrator WebView" }
$button=New-Object Windows.Automation.PropertyCondition([Windows.Automation.AutomationElement]::ControlTypeProperty,[Windows.Automation.ControlType]::Button)
function Get-TestButton([string]$label){
 $name=New-Object Windows.Automation.PropertyCondition([Windows.Automation.AutomationElement]::NameProperty,$label)
 $match=New-Object Windows.Automation.AndCondition($button,$name)
 $deadline=[DateTime]::UtcNow.AddSeconds(5)
 do {
  $controls=$window.FindAll($desc,$match)
  if($controls.Count -gt 0){
   $item=$controls[$controls.Count-1]
   if($item.Current.IsEnabled) { return $item }
  }
  Start-Sleep -Milliseconds 80
 } while ([DateTime]::UtcNow -lt $deadline)
 throw "Could not find $label"
}
function Invoke-TestButton([string]$label) {
 $item=Get-TestButton $label
 $pattern=$null
 if($item.TryGetCurrentPattern([Windows.Automation.InvokePattern]::Pattern,[ref]$pattern)){
  $pattern.Invoke()
 } elseif($item.TryGetCurrentPattern([Windows.Automation.TogglePattern]::Pattern,[ref]$pattern)){
  $pattern.Toggle()
 } else { throw "No invoke or toggle pattern on $label" }
 Write-Output "Clicked $label"
 Start-Sleep -Milliseconds 200
}
function Read-Label([string]$pattern){
 $labels=$window.FindAll($desc,[Windows.Automation.Condition]::TrueCondition)
 foreach($label in $labels) {
  if($label.Current.Name -match $pattern) { return $label.Current.Name }
 }
}
Invoke-TestButton "Skip"
Invoke-TestButton "Rescan PATH"
foreach ($name in @("Coding agents","Bots","API models","Local models")){ Invoke-TestButton $name }
foreach ($name in @("Custom agent","API model","+ Ollama","+ Local endpoint")){
 Invoke-TestButton $name
 Invoke-TestButton "Close"
}
Invoke-TestButton "Brain settings"
$null=Get-TestButton "View releases"
foreach ($theme in @("Light","Dark")){
 Invoke-TestButton $theme
 Invoke-TestButton "Save changes"
}
foreach ($name in @("Projects","Runs","Active","Finished","All","History","Reports","Archive","Tests","Tasks","Summarise all reports","Close")){
 Invoke-TestButton $name
}
foreach ($name in @("Chat","Day lighting","Night lighting","Add team","Close","Expand building")){
 Invoke-TestButton $name
}
foreach ($level in @("Research","Software engineering","Subagents","Clippers","YouTube","More teams","Main office")) {
 Invoke-TestButton $level
 Invoke-TestButton "Interior"
 Invoke-TestButton "Plan"
 Invoke-TestButton "Building"
}
Invoke-TestButton "Main office"
Invoke-TestButton "Interior"
$null=Get-TestButton "You"
Invoke-TestButton "Orchestrator"
$null=Get-TestButton "Expand building"
Invoke-TestButton "Walkthrough"
$null=Get-TestButton "Pause tour"
Start-Sleep -Milliseconds 1150
$frames=Read-Label '^3D office.*[0-9]+ frames'
Write-Output "SampleStart $frames"
$clock=[Diagnostics.Stopwatch]::StartNew()
Start-Sleep -Milliseconds 8000
$frames=Read-Label '^3D office.*[0-9]+ frames'
Write-Output "SampleEnd $frames"
Write-Output ("Elapsed "+ $clock.ElapsedMilliseconds)
Write-Output ("Open "+ (Read-Label '^[0-9]+ MB$'))
Invoke-TestButton "Pause tour"
Invoke-TestButton "Exit building"
Invoke-TestButton "Settings"
$null=Get-TestButton "View releases"
"""


def native_buttons(proc, root, env):
    import base64
    import re

    deadline = time.monotonic() + 50
    while proc.poll() is None and time.monotonic() < deadline:
        paths = list(root.glob("ui-smoke-*/last.jsonl"))
        if len(paths) == 1 and '"event":"bootstrap"' in paths[0].read_text():
            break
        time.sleep(.25)
    else:
        raise RuntimeError("No isolated packaged workspace. Close other Orchestrator windows.")
    pid = paths[0].parent.name.removeprefix("ui-smoke-")
    if not pid.isdecimal() or paths[0].resolve().parent.parent != root.resolve():
        raise ValueError("Unexpected desktop diagnostic directory")
    # The accessibility tree is built after initial rendering.
    time.sleep(2)
    powershell = Path(env["SYSTEMROOT"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    encoded = base64.b64encode(UIA_SCRIPT.encode("utf-16-le")).decode("ascii")
    check = subprocess.run([str(powershell), "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded],
                           env=env | {"SMOKE_PID": pid}, capture_output=True, encoding="utf-8",
                           errors="replace", timeout=90, creationflags=subprocess.CREATE_NO_WINDOW)
    if check.returncode:
        raise RuntimeError("Windows UI Automation failed. " + check.stdout[-280:] + check.stderr[-1400:])
    labels = [v.removeprefix("Clicked ") for v in check.stdout.splitlines() if v.startswith("Clicked ")]
    if not labels or labels[-1] != "Settings":
        raise RuntimeError("The UI Automation run ended before disposing the building view")
    data = dict(controls=labels, clicks=len(labels), driver="Windows UI Automation",
                activePage="Settings", webgl="Orchestrator" in labels)
    reading = re.search(r"^Open (\d+ MB)", check.stdout, re.MULTILINE)
    data["openReading"] = reading[1] if reading else None
    samples = re.findall(r"^Sample(?:Start|End) 3D office.*?(\d+) frames . (.+)$", check.stdout, re.MULTILINE)
    elapsed = re.search(r"^Elapsed (\d+)", check.stdout, re.MULTILINE)
    if len(samples) == 2 and elapsed:
        frames = int(samples[1][0]) - int(samples[0][0])
        seconds = int(elapsed[1]) / 1000
        quality = samples[1][1].strip()
        reduced = "reduced motion" in quality
        data["walkthrough"] = dict(quality=quality.split(" · ")[0], frames=frames, seconds=seconds,
                                   reducedMotion=reduced, fps=None if reduced else round(frames / seconds, 1))
    return data


def launch(exe, root, captures, uia=False):
    launch_args = [str(exe), "--diagnose", "--ui-smoke", "--measure-idle"]
    port = None
    if not uia:
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
    env = environment(root, port)
    with subprocess.Popen(launch_args, cwd=exe.parent, env=env) as proc:
        try:
            if uia:
                result = native_buttons(proc, root, env)
            else:
                from playwright.sync_api import sync_playwright
                with sync_playwright() as engine:
                    page = connect(engine, proc, port)
                    try:
                        result = exercise(page, root, captures)
                        verify_inventory(page, root, result, captures)
                    except Exception:
                        if captures and not page.is_closed():
                            page.screenshot(path=captures / "failure.png")
                        raise
            # CDP is disconnected and the scene is disposed. The desktop
            # writes its private working set after the idle reaper runs.
            code = proc.wait(timeout=120)
            if code:
                raise RuntimeError(f"The desktop exited with status {code}")
            log, = root.glob("ui-smoke-*/last.jsonl")
            records = [json.loads(entry) for entry in log.read_text().splitlines()]
            events = {row["event"]: row["value"] for row in records}
            result["idle"] = events["idle"]
            result["awake"] = events["awake"]
            result["startup"] = events["bootstrap"]
            result["version"] = events["start"]
            return result
        finally:
            if proc.poll() is None:
                subprocess.run([str(Path(os.environ["SystemRoot"]) / "System32" / "taskkill.exe"),
                                "/F", "/T", "/PID", str(proc.pid)],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10)
                if proc.poll() is None:
                    proc.kill()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("exe", nargs="?", type=Path, default=Path("release/Orchestrator-Portable.exe"))
    parser.add_argument("--captures", type=Path, help="Store private screenshots and smoke-test results here.")
    parser.add_argument("--uia", action="store_true", help="Use Windows accessibility controls without CDP or screenshots.")
    args = parser.parse_args()
    exe = args.exe.resolve(strict=True)
    if args.captures:
        args.captures.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="orchestrator-smoke-", ignore_cleanup_errors=True) as temp:
        result = launch(exe, Path(temp), args.captures, args.uia)
    body = json.dumps(result, indent=2)
    print(body)
    if args.captures:
        (args.captures / "result.json").write_text(body, encoding="utf-8")


if __name__ == "__main__":
    main()
