"""Freeze the on-demand worker and stage Tauri's target-specific sidecar."""
import json
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if sys.version_info[:2] != (3, 12):
    raise SystemExit("Use a Python 3.12 environment with requirements-build.txt installed")
sys.path.insert(0, str(ROOT))
from engine import agents

if agents.ERRORS or not agents.BUILTINS:
    raise SystemExit("Invalid adapter bundle: " + "; ".join(agents.ERRORS))
index = ROOT / "build/adapters.json"
index.parent.mkdir(exist_ok=True)
index.write_text(json.dumps(agents.BUILTINS, separators=(",", ":")), encoding="utf-8")
host = next(s.split()[1] for s in subprocess.check_output(
    ["rustc", "-vV"], text=True).splitlines() if s.startswith("host:"))
subprocess.run([sys.executable, "-m", "PyInstaller", "-y", "--onedir",
                "--log-level", "WARN", "--paths", ".",
                "--add-data", f"{index}:.",
                "--add-data", f"{ROOT / 'engine/adapter.schema.json'}:engine", "--name", "engine",
                "--specpath", "build", "--distpath", "build/frozen",
                str(ROOT / "engine/main.py")], cwd=ROOT, check=True)
out = ROOT / "src-tauri/binaries"
out.mkdir(exist_ok=True)
src = ROOT / "build/frozen/engine"
shutil.copy2(src / "engine.exe", out / f"engine-{host}.exe")
if (out / "_internal").exists():
    shutil.rmtree(out / "_internal")
shutil.copytree(src / "_internal", out / "_internal")
