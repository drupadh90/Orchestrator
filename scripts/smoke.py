"""Launch a built desktop binary and require a real WebView -> RPC -> engine reply."""
import argparse
import json
import os
import subprocess
import time
from pathlib import Path

parser = argparse.ArgumentParser()
parser.add_argument("exe", type=Path)
parser.add_argument("--idle", action="store_true")
parser.add_argument("--agent", choices=["codex", "agy"])
args = parser.parse_args()
root = Path(__file__).resolve().parents[1]
identifier = json.loads((root / "src-tauri/tauri.conf.json").read_bytes())["identifier"]
profiles = [json.loads(path.read_bytes()) for path in (root / "adapters").glob("*.json")]
minimum = sum(m["status"] != "unsupported" and not m.get("preset") and not m.get("endpoint") for m in profiles)
if not minimum:
    raise RuntimeError("Missing built-in agent catalog")
log = Path(os.environ["LOCALAPPDATA"]) / identifier / "diagnostics" / "last.jsonl"
previous = log.stat().st_mtime_ns if log.exists() else None
start = time.monotonic()
subprocess.run([args.exe.resolve(), "--diagnose", *(["--measure-idle"] if args.idle else []),
                *(["--test-" + args.agent] if args.agent else [])],
               timeout=180 if args.agent else 105 if args.idle else 40, check=True)
elapsed = time.monotonic() - start
if not log.exists() or log.stat().st_mtime_ns == previous:
    raise RuntimeError("No diagnostics received. Close other running instances and retry.")
data = {r["event"]: r["value"] for r in map(json.loads, log.read_text().splitlines())}
print(json.dumps(data, indent=2))
print(f"Total process time including measurement hold: {elapsed:.3f} seconds")
assert data["bootstrap"]["agents"] >= minimum
if args.agent:
    assert data["connection"]["status"] == "succeeded"
else:
    assert data["awake"]["processes"] >= 3
if args.idle:
    assert 60 <= elapsed < 105
    assert data["idle"]["processes"] < data["awake"]["processes"]
