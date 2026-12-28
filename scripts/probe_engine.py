"""Sample the packaged Windows worker and verify offline fallback in a fresh workspace."""
import ctypes
import json
from pathlib import Path
import subprocess
import tempfile
import time


class Counters(ctypes.Structure):
    _fields_ = [("cb", ctypes.c_ulong), ("faults", ctypes.c_ulong),
                ("peak", ctypes.c_size_t), ("resident", ctypes.c_size_t),
                ("quotas", ctypes.c_size_t * 6), ("private_commit", ctypes.c_size_t),
                ("private_resident", ctypes.c_size_t), ("shared_commit", ctypes.c_ulonglong)]


def sample(process):
    counters = Counters()
    counters.cb = ctypes.sizeof(counters)
    if not ctypes.windll.psapi.GetProcessMemoryInfo(ctypes.c_void_p(int(process._handle)),
                                                   ctypes.byref(counters), counters.cb):
        raise ctypes.WinError()
    return dict(total=round(counters.resident / 1048576, 2),
                private=round(counters.private_resident / 1048576, 2) or None)


def probe():
    binary = Path(__file__).resolve().parents[1] / "build/frozen/engine/engine.exe"
    with tempfile.TemporaryDirectory() as root, subprocess.Popen(
            [str(binary), root], stdin=subprocess.PIPE, stdout=subprocess.PIPE) as worker:
        def call(i, method, **params):
            request = dict(jsonrpc="2.0", id=i, method=method, params=params)
            worker.stdin.write(json.dumps(request).encode() + b"\n")
            worker.stdin.flush()
            for line in worker.stdout:
                reply = json.loads(line)
                if reply.get("id") == i:
                    if "error" in reply:
                        raise RuntimeError(reply["error"])
                    return reply["result"]
            raise RuntimeError("Worker closed unexpectedly")

        try:
            assert call(0, "hello")["protocol"] == 1
            assert call(1, "prepare")
            print("Worker after prepare (MiB)", sample(worker))
            initial = call(2, "bootstrap")
            assert initial["settings"]["brainTier"] == "rules"
            assert not initial["brain"]["awake"] and len(initial["brain"]["tiers"]) == 3
            time.sleep(3)
            print("Worker three seconds after bootstrap (MiB)", sample(worker))
            print("Built-in command profiles", len(initial["agents"]))
            call(3, "settings.save", brainTier="low", brainSetup=True)
            assert call(4, "chat", prompt="Can you help?")["kind"] == "pick"
            assert not call(5, "brain.manage", action="status")["awake"]
            assert call(6, "chat", prompt="What is still running?")["kind"] == "summary"
            assert len(call(7, "bootstrap")["messages"]) == 2
            call(8, "brain.forget", confirmed=True)
            final = call(9, "bootstrap")
            assert not final["messages"] and not final["runs"]
            print("Fallback, local status and forget passed")
        finally:
            worker.stdin.close()
            try:
                worker.wait(timeout=5)
            except subprocess.TimeoutExpired:
                worker.kill()
                raise


if __name__ == "__main__":
    probe()
