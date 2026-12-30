import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from engine import agents


def fake_cli(folder, name, line, code=0):
    if os.name == "nt":
        tool = folder / f"{name}.cmd"
        tool.write_text(f'@echo off\nif not "%~1"=="--version" exit /b 2\necho {line}\nexit /b {code}\n')
    else:
        tool = folder / name
        tool.write_text(f'#!/bin/sh\n[ "$1" = "--version" ] || exit 2\necho {line}\nexit {code}\n')
        tool.chmod(0o755)
    return tool


def test_probe_records_real_paths_versions_and_failures(monkeypatch, tmp_path):
    monkeypatch.setattr(agents, "locations", lambda name: ())
    folder = tmp_path / "agent shims"
    folder.mkdir()
    monkeypatch.setenv("PATH", str(folder))
    codex = fake_cli(folder, "codex", "fake 1.2.3")
    fake_cli(folder, "agy", "cannot start", 9)
    found = {tool["id"]: tool for tool in agents.detect()}
    assert set(found) >= {"codex", "claude", "gemini", "opencode", "aider", "agy", "grok"}
    assert Path(found["codex"]["path"]) == codex
    assert found["codex"]["version"] is None
    assert found["codex"]["status"] == "error"
    assert "native .exe" in found["codex"]["error"] if os.name == "nt" else "Unexpected product" in found["codex"]["error"]
    assert found["agy"]["status"] == "error"
    assert found["agy"]["version"] is None
    assert found["agy"]["error"] and "cannot start" not in found["agy"]["error"]
    assert found["claude"]["status"] == "not installed"
    assert found["claude"]["path"] is None
    assert all(tool["url"].startswith("https://") for tool in found.values())


def test_project_cannot_shadow_path(monkeypatch, tmp_path):
    fake_cli(tmp_path, "codex", "bad")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PATH", "." + os.pathsep)
    assert agents.executable("codex") is None


@pytest.mark.parametrize("agent,expected", [
    ("codex", ["exec", "--cd", "{cwd}", "--sandbox", "workspace-write", "-c", "features.prefer_mxc=true"]),
    ("claude", ["-p"]),
])
def test_builtins_run_fake_cli_scripts(monkeypatch, tmp_path, agent, expected):
    """Only the generated fixture directory is available on PATH."""
    folder = tmp_path / "fake tools"
    folder.mkdir()
    node = shutil.which("node.exe")
    monkeypatch.setenv("PATH", str(folder))
    if os.name == "nt":
        if not node:
            pytest.skip("The npm wrapper test requires a development copy of Node.js")
        # Reproduce npm's shim layout but make any actual batch execution fail.
        original = agents.executable
        monkeypatch.setattr(agents, "executable", lambda name: node if name == "node.exe" else original(name))
        script = folder / "node_modules" / agent / "cli.mjs"
        script.parent.mkdir(parents=True)
        script.write_text("console.log(JSON.stringify(process.argv.slice(2)))")
        tool = folder / f"{agent}.cmd"
        tool.write_text('@exit /b 17\nSET "_prog=node"\n'
                        f'"%_prog%"  "%dp0%\\node_modules\\{agent}\\cli.mjs" %*\n')
    else:
        tool = folder / agent
        tool.write_text(f"#!{sys.executable}\nimport sys, json\nprint(json.dumps(sys.argv[1:]))\n")
        tool.chmod(0o755)
    template = agents.CATALOG[agent][1]
    assert Path(agents.resolve(template)) == tool
    prompt = 'Check "A&B" > %PATH% $(pwd) | $HOME\nand these {cwd} braces'
    command = agents.argv(template, prompt, str(tmp_path))
    assert Path(command[0]).is_absolute()
    assert Path(command[0]).suffix.lower() not in (".cmd", ".bat")
    result = subprocess.check_output(command, cwd=tmp_path, timeout=30)
    assert json.loads(result) == [*(str(tmp_path) if part == "{cwd}" else part for part in expected), prompt]


def test_custom_script_receives_one_cwd_and_one_prompt(tmp_path):
    script = tmp_path / "my fake cli.py"
    script.write_text("import sys, json\nprint(json.dumps(sys.argv[1:]))\n")
    template = f'"{sys.executable}" "{script}" --project {{cwd}} "{{prompt}}"'
    path = str(tmp_path / "repo with spaces")
    prompt = 'Explain "name" & location of {prompt}\\\nTwo lines'
    command = agents.argv(template, prompt, path)
    assert json.loads(subprocess.check_output(command, timeout=10)) == ["--project", path, prompt]
    assert agents.argv(template, "--yolo", path)[-1] == " --yolo"


@pytest.mark.parametrize("template", [
    "", "cli", "cli --text={prompt}", "{prompt} {cwd}", "cli {prompt} {prompt}",
    "cli {prompt} {other}", "cli {prompt}\nnext", "cli --dangerously-skip-permissions {prompt}",
    "cli --sandbox=danger-full-access {prompt}", "cmd.exe /c {prompt}",
    "pwsh -Command {prompt}", "python -c {prompt}", "sh -c {prompt}", "cli | cat {prompt}",
])
def test_invalid_templates(template):
    with pytest.raises(ValueError):
        agents.resolve(template)


def test_missing_executable(monkeypatch, tmp_path):
    monkeypatch.setenv("PATH", str(tmp_path))
    assert agents.resolve("absent {prompt}") is None
    with pytest.raises(ValueError, match="Cannot find"):
        agents.argv("absent {prompt}", "hello", str(tmp_path))


@pytest.mark.skipif(os.name != "nt", reason="Windows batch wrapper handling")
def test_windows_refuses_batch_interpolation(tmp_path):
    script = tmp_path / "my cli.cmd"
    script.write_text("@echo %*\n")
    with pytest.raises(ValueError, match="native .exe"):
        agents.argv(f'"{script}" {{prompt}}', "a & b", str(tmp_path))
