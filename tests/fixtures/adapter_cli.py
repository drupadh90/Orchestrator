"""Offline process fixture. Invoked only via the temporary adapter shims."""
import json
import os
from pathlib import Path
import runpy
import sys


if "ORCH_FIXTURE_CASE" not in os.environ:
    if sys.argv[1:] == ["--version"]:
        print(os.environ["ORCH_FIXTURE_PRODUCT"] + " 1.2.3")
    else:
        print(os.environ["ORCH_FIXTURE_LOGIN"])
    sys.exit(0)
case = os.environ["ORCH_FIXTURE_CASE"]
args = sys.argv[1:]
Path("received.json").write_text(json.dumps(args), encoding="utf-8")

if case.startswith("acp"):
    # Drive the same protocol envelopes used by the transport tests.
    sys.argv = [sys.argv[0], case]
    runpy.run_path(os.environ["ORCH_FIXTURE_PEER"], run_name="__main__")
    sys.exit(0)

field = os.environ.get("ORCH_FIXTURE_FIELD")
print('{"type":"start"}' if field else "Reading project", flush=True)
# Synchronize with the test instead of hoping the OS schedules it quickly.
# Stop is tested against a live child blocked here, before the final answer.
if not sys.stdin.readline():
    sys.exit(18)
if case == "fail":
    print("Fixture provider refused the task", file=sys.stderr)
    sys.exit(17)
if case == "missing":
    print('{"type":"done"}')
    sys.exit(0)
if "--output-last-message" in args:
    target = Path(args[args.index("--output-last-message") + 1])
    target.write_text("Fixture answer", encoding="utf-8")
    print("tokens used\n12")
elif field:
    value = "Fixture answer"
    for part in reversed(field.split(".")):
        value = {part: value}
    print(json.dumps(value))
else:
    print("Fixture answer")
