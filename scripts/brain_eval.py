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


# This second set is excluded from development and prompt iteration.
HELD_OUT = [
    ("route_task", "codex", ["Can Codex remove this duplicate branch?", "Delegate the pagination bug to codex"]),
    ("route_task", "claude", ["Claude, please refactor the fixtures", "Send Claude a request for a migration plan"]),
    ("route_task", "bot", ["Could the bot outline two alternatives?"]),
    ("run_agents", "claude codex", ["I want independent solutions from Claude and Codex", "Get both Codex and Claude to solve the race"]),
    ("split_task", "claude codex", ["Assign packaging to Codex, documentation to Claude", "Codex handles indexes whereas Claude examines the API"]),
    ("check_status", "", ["Any progress on my queue?", "Which assignments are pending right now?"]),
    ("summarise_reports", "", ["Recap the run results", "Did yesterday’s checks succeed?"]),
    ("ask_user", "", ["Help me do that", "Try again"]),
    ("reply", "", ["Good evening", "Define a merge conflict"]),
]


def examples(cases=CASES):
    for kind, ids, commands in cases:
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


def score(generate, cases=CASES):
    results = []
    for text, kind, ids in examples(cases):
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
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--root", type=Path, help="Existing data directory containing verified assets")
    source.add_argument("--provider", choices=("codex", "claude", "grok"),
                        help="Use an existing authenticated CLI. Requires --approve-provider-requests.")
    parser.add_argument("--approve-provider-requests", action="store_true",
                        help="Acknowledge possible provider charges for every synthetic prompt")
    parser.add_argument("--tier", choices=("low", "balanced", "performance"), default="low")
    parser.add_argument("--local-provider", action="store_true",
                        help="Exercise the compatible-local provider against a private loopback llama-server")
    parser.add_argument("--held-out", action="store_true")
    args = parser.parse_args()
    cases = HELD_OUT if args.held_out else CASES
    start = time.monotonic()
    if args.local_provider and not args.root:
        parser.error("Supply --root with verified weights for a loopback provider test")
    if args.local_provider:
        from engine.localbrain import Server
        from engine.remote import execute
        from engine.models import Cancellation

        def guard():
            if time.monotonic() - start > 90:
                raise TimeoutError("Server failed to start")

        label = f"compatible-local ({args.tier})"
        server = Server(args.root.resolve() / "brain", args.tier, guard)
        agent = dict(provider="compatible-local", model=f"http://127.0.0.1:{server.port}/v1 | {server.alias}")
        try:
            results = score(lambda prompt: execute(agent, prompt, server.key, Cancellation(),
                                                   lambda _: None, {"test": False}, {}), cases)
        finally:
            server.close()
    elif args.root:
        from engine.localbrain import LocalBrain
        brain = LocalBrain(args.root.resolve(), lambda *_: None)
        label = args.tier
        try:
            results = score(lambda p: brain.generate(args.tier, p, 60, lambda *_: None), cases)
            print("Resident server after evaluation (MiB)", brain.status()["usedMiB"])
            if brain.error:
                print("Last inference failed", brain.error)
        finally:
            brain.close()
    elif args.provider:
        if not args.approve_provider_requests:
            parser.error("Provider evaluation requires explicit approval of potential charges")
        from engine import agents
        from engine.brain import subscription
        from engine.models import Cancellation
        label = args.provider
        agent = agents.entry(agents.BUILTINS[label]) | dict(path=agents.locate(label), connected=True)
        if not agent["path"]:
            parser.error("Install and authenticate the selected CLI first")
        results = score(lambda prompt: subscription(agent, prompt, Cancellation()), cases)
    else:
        label = "Stub"
        replies = {instruction(t, CONTEXT): canned(t, k, ids) for t, k, ids in examples(cases)}
        results = score(replies.__getitem__, cases)
    for row in results:
        print(json.dumps(row))
    print(label, "held-out" if args.held_out else "development", sum(r[-1] for r in results), "/", len(results),
          "elapsed", round(time.monotonic()-start, 1), "s")
