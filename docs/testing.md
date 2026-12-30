# Windows verification guide

Run these PowerShell commands in the repository root. Use a Windows desktop session with WebView2, Git, Python 3.12, Node.js with npm, and a working Rust Windows toolchain. The packaging script also needs NSIS, which Tauri normally stages during an NSIS build.

See [the current measurement report](verification-0.4.0.md) for observed results, [model evidence](brain.md) for routing scores and [live trials](live-results.md) for the difference between a receipt, a reply and a verified edit.

## Checks on hosted runners

On the verification branch, the [desktop workflow](../.github/workflows/acceptance.yml) builds both packages, runs Python, frontend, Rust and portable app checks, then tests setup and removal in the runner’s temporary folder. The [interaction workflow](../.github/workflows/interaction.yml) runs a separate Windows speech test with a generated question and exercises the compiled client. [Model trials](../.github/workflows/brain-trials.yml) use fresh runner directories. The separate [provider trial](../.github/workflows/provider-trial.yml) uses a disposable Qwen 4B server on the hosted runner’s loopback interface to exercise the connection and reporting path. These workflows never publish a release. Their path filters allow a change to a browser test or a document without repeating multi-gigabyte model downloads.

## Local checks

```powershell
py -3.12 -m venv .venv
$env:Path = "$PWD\.venv\Scripts;$env:Path"
python -m pip install -r requirements-build.txt
npm ci
python -m pytest -q
npm test
npm run build
python scripts/freeze.py
python scripts/probe_engine.py
python scripts/probe_routing.py
python scripts/brain_eval.py
python scripts/agents.py --check
cargo test --locked --manifest-path src-tauri/Cargo.toml
cargo build --locked --manifest-path src-tauri/Cargo.toml
```

Staging the frontend and frozen worker first supplies the assets, target-specific executable and Python runtime required by the Tauri build. Repeat the build and freeze steps after changing those sources. **npm run dev** also freezes the worker and starts Tauri with watching disabled. Restart it after edits.

| Check | Evidence and limits |
| --- | --- |
| pytest | Uses fake CLI scripts, simulated provider responses and temporary local Git repositories. The push fixture uses a disposable local bare remote. These tests do not establish provider authentication or server availability. |
| Vitest | Checks frontend logic, including IPC arguments, terminal bounds, review decisions and command navigation. It does not drive native dialogs or prove visual layout. |
| Cargo tests | Exercise the Rust bridge, process accounting, PTY output, descendant cancellation, and key validation. |

The optional Windows keychain test writes and removes a unique disposable credential under the current login. It does not require a real API key.

```powershell
cargo test --locked --manifest-path src-tauri/Cargo.toml windows_keychain_roundtrip -- --ignored
```

## Desktop and portable checks

Quit all other instances from the tray before each check. The single-instance guard can otherwise direct launches to the existing application. Run the app normally for a manual walkthrough, or use the diagnostic runner for an automated launch check.

```powershell
python scripts/smoke.py src-tauri/target/debug/orchestrator.exe
npm run package
python scripts/checksums.py --check
$portable = (Get-Item -LiteralPath release/Orchestrator-Portable.exe).FullName
python scripts/smoke.py "$portable"
python scripts/smoke.py "$portable" --idle
```

The runner passes `--diagnose` and reads a new `last.jsonl` from `%LOCALAPPDATA%\org.orchestrator.desktop\diagnostics`. This separate workspace can retain previous diagnostic runs and cached detection. It still uses your Windows session, installed tools, CLI accounts and system environment. The normal check requires the webview to request workspace data and the worker to return at least as many agent records as there are runnable bundled command and stdio profiles. Missing CLIs also have records.

Read the measurements as follows.

- **bootstrap.ms** measures from Rust startup to the first workspace reply. Portable self-extraction happens before this clock starts. For a true cold-start check, time opening the executable to a usable window separately on a fresh system.
- **awake.app** and **idle.app** measure app-process memory in MiB, with tracked CLI trees reported separately in **runs**. **private** indicates whether Windows supplied private working sets throughout. A false value indicates a resident-memory fallback. Compare like measurements with the 120 MB goal.
- **--idle** holds the app open through the worker timeout. The script checks for a smaller process count after at least 60 seconds. Confirm in Task Manager that the matching worker exited. When present, **idleCpuPercentOfOneCore** estimates CPU use across a 25-second sample.
- The reported total duration includes measurement delays. Review memory, CPU and startup readings yourself. The smoke assertions do not enforce the performance targets.

## Startup profiling

Run these separately with the desktop closed. The first command includes extraction and the retirement check. The second launches the unpacked release executable.

```powershell
.\scripts\profile.ps1 -Idle
.\scripts\profile.ps1 -Executable src-tauri/target/release/orchestrator.exe
```

The profiler uses Windows file notifications. **wallMs** runs from process launch to observation of the workspace response, including any time spent extracting the portable payload. **workerReady.spawnAndHandshakeMs** counts the worker startup within the Rust clock. **webviewRequest.ms** is when the bridge first handles the webview request. The two overlap. **detection.ms** times a background scan when the cached result is missing or expired. Short diagnostic sessions can end before this event. **launchedProcessWorkingSetMiB** is a separate working-set sample at bootstrap and includes shared pages. In idle mode the profiler samples that process again 55 seconds later, just before the worker timeout. Do not add it to the private total for the direct executable.

## Optional live agent check

**This sends a real prompt and may use paid credits.** Verify the CLI path, login and account first. The following command requests exactly `OK` from Codex through the packaged app. Substitute `agy` for `codex` to test Antigravity. Run each separately from the idle check.

```powershell
python scripts/smoke.py "$portable" --agent codex
```

Inspect **connection.status** and the diagnostic run log. This checks a short connection prompt. It does not demonstrate that the agent can edit a project, pass tests or complete a longer task.

## Manual release checklist

1. In a clean Windows test account, open the setup executable in `release`. Verify the installer appears, complete installation and launch the installed app. Repeat the smoke check against the installed application executable, not the installer.
2. Follow the [usage guide](usage.md) in a disposable Git project. Check keyboard navigation, attachment paths, project switching, Stop and tray restoration. Test both themes and resize to the minimum window.
3. With two authorised tools, submit one comparison task. Verify separate branches, an unchanged original checkout, the approvals shown in **Review diff** and **Compare**, and rejection after a post-review edit. Use only a disposable local remote for push testing.
4. Export settings to a new file, inspect it for secrets, then import into a separate test workspace. Verify that environment values and keys were excluded, imported connections need a test and the brain defaults to rules.
5. Confirm **View releases** opens the project’s latest release and does not begin an installation.
