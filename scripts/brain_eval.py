"""Score action name and exact agent IDs. Fixtures measure wiring, not intelligence."""
import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from engine.planning import instruction, validate

CONTEXT = {"connected": {"codex": "edit-files", "claude": "edit-files", "bot": "chat"}, "project": "sample"}
CASES = [
    ("route_task", "codex", ["Get Codex to repair the parser", "Codex should check the login code", "Ask codex to test the build"]),
    ("route_task", "claude", ["Use Claude to write a README", "Have claude fix the UI", "Let Claude handle the refactor"]),
    ("route_task", "bot", ["Ask bot what a worktree is", "Get bot to explain OAuth", "Ask bot for a short overview"]),
    ("run_agents", "claude codex", ["Have Claude and Codex both solve this", "Ask Codex and Claude to each fix this bug",
                                  "Compare both Claude and Codex on writing a router", "Run the same task on Claude and Codex"]),
    ("split_task", "claude codex", ["Codex writes tests while Claude updates docs", "Split work: Claude does UI, Codex does server",
                                  "Use Codex for parser and Claude for tests", "Have Claude document it and Codex implement it"]),
    ("check_status", "", ["What is still running?", "How far along are we?", "Show current progress", "What is the queue status?"]),
    ("summarise_reports", "", ["Summarise all reports", "What were the results?", "Compare the finished reports", "Show the last run reports"]),
    ("ask_user", "", ["Fix it", "Do the thing", "Make this better somehow", "Build something"]),
    ("reply", "", ["Hello", "How are you?", "Thanks!", "What is a Git branch?"]),
]


def examples():
    for kind, ids, commands in CASES:
        for text in commands:
            yield text, kind, sorted(ids.split())


def canned(text, kind, ids):
    action = {"action": kind}
    if kind == "route_task":
        action.update(agent=ids[0], task=text)
    if kind == "run_agents":
        action.update(agents=ids, task=text)
    if kind == "split_task":
        action.update(tasks={key: "Work on " + key for key in ids})
    if kind in ("ask_user", "reply"):
        action["text"] = "What should I verify?" if kind == "ask_user" else "Hello"
    return json.dumps(action)


def score(generate):
    results = []
    for text, kind, ids in examples():
        try:
            output = generate(instruction(text, CONTEXT))
            a = validate(output, CONTEXT["connected"])
            found = sorted(a.get("agents") or a.get("tasks") or ([a["agent"]] if a.get("agent") else []))
            results.append((text, kind, a["action"], found, a["action"] == kind and ids == found))
        except Exception as exc:
            results.append((text, kind, type(exc).__name__, [], False))
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, help="Existing app data directory with verified low model and runtime")
    args = parser.parse_args()
    start = time.monotonic()
    if args.root:
        from engine.localbrain import LocalBrain
        brain = LocalBrain(args.root.resolve(), lambda *_: None)
        try:
            results = score(lambda p: brain.generate("low", p, 60, lambda *_: None))
        finally:
            brain.close()
    else:
        replies = {instruction(t, CONTEXT): canned(t, k, ids) for t, k, ids in examples()}
        results = score(replies.__getitem__)
    for row in results:
        print(json.dumps(row))
    print("Low" if args.root else "Stub", sum(r[-1] for r in results), "/", len(results),
          "elapsed", round(time.monotonic()-start, 1), "s")
