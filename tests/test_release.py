"""Exercise both release assets and the documented PowerShell pipeline offline."""
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import shutil
import subprocess
import threading

import pytest

from scripts.checksums import checksums


ROOT = Path(__file__).resolve().parents[1]
SETUP = "Orchestrator-Setup.exe"
PORTABLE = "Orchestrator-Portable.exe"


def fixture_release(path):
    (path / SETUP).write_bytes(b"inert installer fixture")
    (path / PORTABLE).write_bytes(b"inert portable fixture")
    checksums(path, "Orchestrator")


def test_release_checksums(tmp_path):
    fixture_release(tmp_path)
    checksums(tmp_path, "Orchestrator", check=True)
    (tmp_path / PORTABLE).write_bytes(b"tampered")
    with pytest.raises(ValueError, match="does not match"):
        checksums(tmp_path, "Orchestrator", check=True)
    (tmp_path / SETUP).write_bytes(b"")
    with pytest.raises(ValueError, match="empty"):
        checksums(tmp_path, "Orchestrator")


@pytest.mark.parametrize("scenario", ["success", "checksum mismatch", "missing entry", "duplicate entry"])
def test_install_pipeline(tmp_path, scenario):
    shell = shutil.which("powershell.exe") or shutil.which("pwsh")
    if not shell:
        pytest.skip("PowerShell is required to run the Windows installer fixture")
    fixture_release(tmp_path)
    sums = tmp_path / "SHA256SUMS.txt"
    if scenario == "checksum mismatch":
        (tmp_path / SETUP).write_bytes(b"tampered")
    elif scenario == "missing entry":
        sums.write_bytes(sums.read_bytes().replace(SETUP.encode(), b"wrong.exe"))
    elif scenario == "duplicate entry":
        sums.write_bytes(sums.read_bytes() * 2)

    handler = partial(SimpleHTTPRequestHandler, directory=str(tmp_path))
    with ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
        base = f"http://127.0.0.1:{server.server_port}"
        script = (ROOT / "install.ps1").read_text(encoding="utf-8")
        url = "https://github.com/drupadh90/Orchestrator/releases/latest/download"
        assert script.count(url) == 1
        (tmp_path / "install.ps1").write_text(script.replace(url, base), encoding="utf-8")
        # Exercise both real downloads and hashing. Intercept only the final UI launch.
        harness = r"""
$ErrorActionPreference = 'Stop'
function Start-Process {
    param([string]$FilePath, [switch]$Wait, [switch]$PassThru)
    Set-Content -LiteralPath launch.txt -Value $FilePath -Encoding ascii
    if ((Get-Content -Raw -LiteralPath $FilePath) -cne 'inert installer fixture') {
        throw 'Unexpected bytes reached launch'
    }
    [PSCustomObject]@{ ExitCode = 0 }
}
irm -UseBasicParsing '__BASE__/install.ps1' | iex
"""
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            result = subprocess.run(
                [shell, "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", harness.replace("__BASE__", base)],
                cwd=tmp_path, capture_output=True, timeout=30,
            )
        finally:
            server.shutdown()
            thread.join(timeout=5)
    marker = tmp_path / "launch.txt"
    if scenario == "success":
        assert result.returncode == 0, result.stderr
        staged = Path(marker.read_text(encoding="ascii").strip())
        assert staged.name == SETUP and not staged.exists()
    else:
        assert result.returncode != 0
        expected = b"SHA256 mismatch" if scenario == "checksum mismatch" else b"exactly one SHA256"
        assert expected in result.stderr, result.stderr
        assert not marker.exists()
