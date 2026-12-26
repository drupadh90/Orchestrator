"""Build a no-install distribution with Tauri's NSIS compiler."""
import json
import os
import shutil
import subprocess
from pathlib import Path

from checksums import checksums

root = Path(__file__).resolve().parents[1]
config = json.loads((root / "src-tauri/tauri.conf.json").read_text())
name = config["productName"]
version = json.loads((root / "package.json").read_text())["version"]
binary = root / "src-tauri/target/release"
out = root / "release"
out.mkdir(exist_ok=True)
installer, = (binary / "bundle/nsis").glob(f"*{version}*setup.exe")
shutil.copy2(installer, out / f"{name}-Setup.exe")
compiler = shutil.which("makensis") or next(
    (Path(os.environ["LOCALAPPDATA"]) / "tauri").rglob("makensis.exe"), None)
if not compiler:
    raise SystemExit("Install NSIS 3 or build the Tauri NSIS package first")
script = root / "build/portable.nsi"
script.write_text(fr"""
Unicode true
RequestExecutionLevel user
SilentInstall silent
AutoCloseWindow true
SetCompressor zlib
Name "{name}"
Icon "{root}\src-tauri\icons\icon.ico"
OutFile "{out}\{name}-Portable.exe"
!include "FileFunc.nsh"
Section
  InitPluginsDir
  SetOutPath "$PLUGINSDIR"
  File "{binary}\orchestrator.exe"
  File "{binary}\engine.exe"
  File /nonfatal "{binary}\*.dll"
  File /r "{binary}\_internal"
  ${{GetParameters}} $0
  ExecWait '"$PLUGINSDIR\orchestrator.exe" $0' $1
  SetErrorLevel $1
SectionEnd
""", encoding="utf-8-sig")
subprocess.run([str(compiler), "/V2", str(script)], check=True)
checksums(out, name)
print(f"Built both Windows executables and SHA256SUMS.txt in {out}")
