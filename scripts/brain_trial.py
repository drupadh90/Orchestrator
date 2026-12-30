"""Explicit Windows acceptance check. Uses a temporary directory and downloads real assets."""
import argparse
from pathlib import Path
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from engine.localbrain import LocalBrain, RUNTIME, TIERS, _vc_error
from scripts.brain_eval import CASES, HELD_OUT, score


def trial(tier, folder):
    problem = _vc_error()
    if problem:
        raise RuntimeError(problem)
    paused = False
    seen = {}

    def progress(name, payload):
        nonlocal paused
        if name == "brain.progress":
            transfer, received = payload["id"], payload["received"]
            if received < seen.get(transfer, 0):
                raise ValueError("Progress regressed")
            seen[transfer] = received
            if not paused and received > RUNTIME["size"] + 1024 * 1024 and not payload["done"]:
                paused = True
                brain.manage({"action": "pause"})

    brain = LocalBrain(folder, progress)
    try:
        for expected in ("paused", "complete"):
            brain.manage({"action": "download", "tier": tier})
            deadline = time.monotonic() + 1800
            while True:
                state = brain.status()
                download = state["download"]
                if download["done"] and not state["verifying"]:
                    break
                if time.monotonic() >= deadline:
                    raise TimeoutError("Download or verification exceeded 30 minutes")
                time.sleep(.5)
            if download["phase"] != expected:
                raise ValueError(download["error"] or f"Expected {expected}")
            print(tier, expected, download["received"], "bytes", flush=True)
        model = next(s for s in state["tiers"] if s["id"] == tier)
        if not paused or not model["installed"] or not state["runtime"]:
            raise RuntimeError("Pause/resume or verification failed")
        for label, cases in (("development", CASES), ("held-out", HELD_OUT)):
            start = time.monotonic()
            results = score(lambda p: brain.generate(tier, p, 70, lambda *_: None), cases)
            for item in results:
                print(item)
            print(tier, label, sum(row[-1] for row in results), "/", len(results),
                  "elapsed", round(time.monotonic() - start, 1), "seconds",
                  "resident MiB", brain.status()["usedMiB"], flush=True)
            if not any(row[-1] for row in results):
                raise RuntimeError(brain.error or "No valid routing results")
    finally:
        brain.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tier", required=True, choices=TIERS)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="brain-trial-", ignore_cleanup_errors=True) as directory:
        trial(args.tier, Path(directory))
