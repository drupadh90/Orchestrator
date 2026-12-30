"""Click-test the compiled client with real workspace data, without a Tauri window.

Build with npm run build. Install Playwright and run python scripts/headless.py
(--channel msedge on Windows). Only the native transport and dialogs are shimmed.
The temporary profile has no connected accounts. No CLI or model is installed,
no microphone is opened, and no credentials are requested.
"""
import argparse
from collections import deque
import json
import os
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright

from packaged_smoke import exercise

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from engine import agents
from engine.config import scrub
from engine.service import Service

ORIGIN = "https://headless.invalid/"
BRIDGE = """
const handles = new Map(), subscriptions = new Map()
let next = 0
window.sendNativeEvent = (name, payload) => {
  for (const [id, event] of subscriptions) {
    if (event === name) handles.get(id)?.({event, id, payload})
  }
}
window.__TAURI_INTERNALS__ = {
  transformCallback: cb => { handles.set(++next, cb); return next },
  unregisterCallback: id => handles.delete(id),
  invoke: async (cmd, args={}) => {
    if (cmd === 'plugin:event|listen') {
      subscriptions.set(args.handler, args.event)
      return args.handler
    }
    if (cmd === 'plugin:event|unlisten') {
      subscriptions.delete(args.eventId)
      return
    }
    const {value, events} = await window.invokeDesktop(cmd, args)
    for (const [name, payload] of events) window.sendNativeEvent(name, payload)
    return value
  }
}
window.__TAURI_EVENT_PLUGIN_INTERNALS__ = {
  unregisterListener: (_event, id) => subscriptions.delete(id)
}
"""


def isolate(root):
    # Keep discovery out of the developer's real profiles and executable paths.
    git = Path(shutil.which("git")).resolve()
    binary = root / "bin"
    binary.mkdir()
    if os.name == "nt":
        binary = git.parent
    else:
        (binary / "git").symlink_to(git)
    profile = root / "profile"
    profile.mkdir()
    for key in ("HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "ProgramFiles", "ProgramFiles(x86)",
                "UV_TOOL_BIN_DIR", "NPM_CONFIG_PREFIX", "PIPX_BIN_DIR"):
        os.environ[key] = str(profile)
    os.environ["PATH"] = str(binary)
    if any(row["path"] for row in agents.paths_only(agents.BUILTINS)):
        raise RuntimeError("Unexpected installed CLI in test profile")


def additional(page, root, logs, confirmations):
    dialog = page.get_by_role("dialog")
    nav = page.get_by_role("navigation", name="Workspace", exact=True)

    def button(label, scope=None):
        (scope or page).get_by_role("button", name=label, exact=True).click()
        logs.append(label)

    button("Agents", nav)
    if os.name == "nt":
        proposal = page.get_by_title("Connect managed Codex", exact=True)
        proposal.click()
        logs.append("Review managed Codex")
        expect(proposal).to_be_enabled()
        assert "Connect managed Codex?" in confirmations
    button("Custom agent")
    button("Add variable", dialog)
    dialog.get_by_label("Variable 1", exact=True).fill("CI")
    dialog.get_by_label("Value 1", exact=True).fill("true")
    button("Remove variable 1", dialog)
    expect(dialog.get_by_label("Variable 1", exact=True)).to_have_count(0)
    dialog.get_by_placeholder("My local agent").fill("Validation")
    dialog.locator("textarea").fill("missing-placeholder")
    button("Save agent", dialog)
    expect(dialog.get_by_role("alert")).to_contain_text("{prompt}")
    dialog.locator("textarea").fill("unavailable-test-cli --force {prompt}")
    button("Save agent", dialog)
    expect(dialog.get_by_role("alert")).to_contain_text("sandbox")
    dialog.locator("textarea").fill("unavailable-test-cli {prompt}")
    button("Save agent", dialog)
    expect(dialog).to_have_count(0)
    button("Edit Validation")
    expect(dialog.locator("textarea")).to_have_value("unavailable-test-cli {prompt}")
    button("Cancel", dialog)
    button("API model")
    dialog.locator("select").first.select_option(value="compatible")
    url = dialog.get_by_label("Endpoint URL", exact=True)
    expect(url).to_be_visible()
    expect(dialog.get_by_role("button", name="Fetch models")).to_be_disabled()
    url.fill("https://api.invalid/v1")
    dialog.get_by_placeholder("Choose or enter an exact model ID").fill("local-validation")
    button("Fetch models", dialog)
    expect(dialog.get_by_role("alert")).to_contain_text("Enter an API key")
    password = dialog.locator("input[type=password]")
    password.fill("invalid space")
    button("Test connection", dialog)
    expect(dialog.get_by_role("alert")).to_contain_text("printable ASCII")
    expect(password).to_have_value("invalid space")
    # Simulate a vault rejecting a write. Use only this literal test string.
    dialog.get_by_placeholder("Code reviewer").fill("Rejected profile")
    password.fill("test-placeholder")
    button("Save profile", dialog)
    expect(dialog.get_by_role("alert")).to_contain_text("Windows could not update the key")
    expect(password).to_have_value("test-placeholder")
    button("Cancel", dialog)

    button("Runs", nav)
    for filter_name in ("Active", "Finished", "All"):
        button(filter_name, page.get_by_role("group", name="Filter runs"))
        expect(page.get_by_role("button", name=filter_name, exact=True)).to_have_attribute("aria-pressed", "true")
    button("Projects", nav)
    button("Refresh")
    button("Open chat")
    button("Call Orchestrator")
    expect(page.get_by_role("button", name="Call Orchestrator")).to_be_enabled()
    assert "Voice call" in confirmations and page.locator(".call-card").count() == 0
    task = page.get_by_label("Task", exact=True)
    task.fill("Preserve this draft")
    button("Attach files or images")
    expect(page.locator(".composer")).to_contain_text("1/40 paths")
    page.evaluate("path => window.sendNativeEvent('tauri://drag-drop',{paths:[path]})", str(root / "note.txt"))
    expect(page.locator(".composer")).to_contain_text("1/40 paths")
    page.evaluate("""() => window.sendNativeEvent('tauri://drag-drop',
      {paths:Array.from({length:41}, (_,i) => 'file-' + i)})""")
    expect(page.get_by_role("alert")).to_contain_text("up to 40")
    button("Dismiss error")
    button("note.txt", page.locator(".composer"))
    button("Attach folders")
    button("references", page.locator(".composer"))
    button("Projects", nav)
    button("Add project")
    expect(task).to_have_value("")
    page.get_by_label("Current project", exact=True).select_option(label="sample project")
    expect(task).to_have_value("Preserve this draft")
    expect(page.get_by_role("alert")).to_have_count(0)


def exercise_speech(page, service, logs, speech):
    """Drive real Windows recognition, rules chat and synthesis with an in-memory WAV."""
    from queue import Empty, Queue
    import time
    from engine import voice
    from voice_check import synthetic_script

    if os.name != "nt" or service.settings()["brainTier"] != "rules" or service.list_runs():
        raise RuntimeError("The call needs an empty Windows test profile in rules mode")
    if any(row["connected"] for row in service.catalog()):
        raise RuntimeError("Unexpected account in call test")
    callbacks = Queue()
    pending = deque()
    original = voice._SCRIPT, service.post, service.emit
    states = []

    def emit(name, data):
        if name.startswith("voice."):
            pending.append([name, data])
        else:
            original[2](name, data)

    def wait_for(expected):
        end = time.monotonic() + (70 if expected == "listening" else 30)
        while time.monotonic() < end:
            while pending:
                name, data = pending.popleft()
                state = data.get("state", "heard")
                if state == "error":
                    raise RuntimeError(data["error"])
                states.append(state)
                page.evaluate("([name, data]) => window.sendNativeEvent(name,data)", [name, data])
                # Let the UI complete the render before the next speech event.
                page.wait_for_timeout(80)
                if state == expected:
                    return data
            try:
                callbacks.get(timeout=.1)()
            except Empty:
                page.wait_for_timeout(50)
        raise TimeoutError(f"Expected {expected}. Observed {states}")

    def click(label):
        page.get_by_role("button", name=label, exact=True).click()
        logs.append(label)

    try:
        voice._SCRIPT = synthetic_script()
        service.post, service.emit = callbacks.put, emit
        speech["active"] = True
        page.get_by_label("Task", exact=True).fill("")
        click("Call Orchestrator")
        wait_for("listening")
        heard = wait_for("heard")["text"]
        assert "status" in heard.lower()
        wait_for("speaking")
        expected = "There are no runs in this project yet."
        assert speech["spoken"] == [expected]
        expect(page.locator(".chat-feed")).to_contain_text(expected)
        expect(page.locator(".call-card")).to_contain_text(heard)
        click("Mute")
        wait_for("muted")
        click("Unmute")
        wait_for("listening")
        click("End call")
        wait_for("ended")
        expect(page.locator(".call-card")).to_have_count(0)
        assert not service.voice_active and service.speech.child.poll() is not None
        assert not service.list_runs()
        print("Speech controls passed", states, heard, expected)
    finally:
        speech["active"] = False
        if getattr(service, "speech", None):
            service.speech.close()
        voice._SCRIPT, service.post, service.emit = original


def run(browser, root, capture, voice_ui=False):
    isolate(root)
    dist = (ROOT / "dist").resolve()
    data = root / "ui-smoke-headless"
    second = root / "another project"
    second.mkdir()
    (root / "note.txt").write_text("reference", encoding="utf-8")
    (root / "references").mkdir()
    events, errors, confirmations = deque(), [], []
    service = Service(data, lambda name, body: events.append([name, body]) if name == "changed" else None)
    app = json.loads((ROOT / "src-tauri/tauri.conf.json").read_bytes())
    version = json.loads((ROOT / "package.json").read_bytes())["version"]

    speech = {"active": False, "spoken": []}

    def invoke(cmd, args):
        if cmd == "plugin:app|name":
            value = app["productName"]
        elif cmd == "plugin:app|version":
            value = version
        elif cmd == "window_idle":
            value = None
        elif cmd == "plugin:dialog|message":
            confirmations.append(args.get("title"))
            value = "Start call" if speech["active"] and args.get("title") == "Voice call" else "Cancel"
        elif cmd == "rpc" and args["method"] == "voice.control" and speech["active"]:
            params = args["params"]
            if params["action"] == "speak":
                speech["spoken"].append(params["text"])
            value = service.call("voice.control", params)
        elif cmd == "plugin:dialog|open":
            opts = args["options"]
            if opts.get("multiple"):
                value = [str(root / ("references" if opts.get("directory") else "note.txt"))]
            else:
                value = str(second)
        elif cmd == "store_key" and args.get("key") == "test-placeholder":
            raise ValueError("Simulated vault failure")
        elif cmd == "rpc" and args["method"] == "agent.plan" and args.get("params") == {
                "id": "codex", "action": "install"}:
            value = service.call("agent.plan", args["params"])
        elif cmd == "rpc" and args["method"] in {
                "bootstrap", "settings.save", "agent.save", "reports.page", "history", "reports.summary", "project.add", "chat"}:
            params = args.get("params", {})
            if args["method"] == "project.add" and Path(params["path"]).resolve().parent != root:
                raise ValueError("Project lies outside temporary workspace")
            value = scrub(service.call(args["method"], params))
        else:
            errors.append("Unexpected desktop command: " + args.get("method", cmd))
            raise ValueError(errors[-1])
        result = {"value": value, "events": list(events)}
        events.clear()
        return result

    def resource(route):
        url = urlsplit(route.request.url)
        path = (dist / (url.path.lstrip("/") or "index.html")).resolve()
        if not route.request.url.startswith(ORIGIN) or not path.is_relative_to(dist) or not path.is_file():
            return route.abort()
        return route.fulfill(path=path)

    page = browser.new_page(viewport={"width": 1440, "height": 940}, service_workers="block")
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.route("**/*", resource)
    page.expose_function("invokeDesktop", invoke)
    page.add_init_script(BRIDGE)
    try:
        page.goto(ORIGIN)
        result = exercise(page, root, None)
        additional(page, root, result["controls"], confirmations)
        if voice_ui:
            exercise_speech(page, service, result["controls"], speech)
        if errors or any(agent["connected"] for agent in service.catalog()):
            raise RuntimeError(errors or "Unexpected connected agent")
        print(json.dumps({"clicks": len(result["controls"]), "webgl": result["webgl"],
                          "walkthrough": result.get("walkthrough"), "controls": result["controls"]}, indent=2))
    except Exception:
        if capture:
            page.screenshot(path=capture)
        print("Page errors:", errors, file=sys.stderr)
        raise
    finally:
        page.close()
        service.local.close()
        service.db.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--channel", choices=("msedge", "chrome"))
    parser.add_argument("--failure-capture", type=Path)
    parser.add_argument("--voice-ui", action="store_true",
                        help="Windows only. Use synthetic speech through the Chat controls, no audio devices.")
    args = parser.parse_args()
    with TemporaryDirectory(prefix="headless-") as temp, sync_playwright() as pw:
        chromium = pw.chromium.launch(channel=args.channel, headless=True)
        try:
            run(chromium, Path(temp).resolve(), args.failure_capture, args.voice_ui)
        finally:
            chromium.close()
