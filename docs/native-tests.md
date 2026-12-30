# Windows desktop checks

Run these checks on Windows with the build prerequisites from the README. Build the current frontend and frozen engine before testing the packaged app. Close other Orchestrator windows first because the app enforces a single instance.

```powershell
python -m pytest -q tests/test_projects.py tests/test_review.py tests/test_git_safety.py
npm run package
cargo test --locked --manifest-path src-tauri/Cargo.toml
python -m pip install playwright
python scripts/packaged_smoke.py release/Orchestrator-Portable.exe --captures build/portable-smoke
```

To check the installed build, pass the path to its `orchestrator.exe` instead. Playwright attaches to [the app’s own WebView2](https://playwright.dev/python/docs/webview2) through an ephemeral loopback debugging port. The runner selects a fresh temporary user-data folder and workspace. Use a trusted desktop for this test. Other local processes can potentially access a debugging port while it is open.

The runner checks setup and Escape, page navigation, connection dialogs, theme changes, history and report controls, a local project and report request, and the office controls. It creates the project through the native RPC so a Windows folder picker is unnecessary. The package-only check registers a small local Inventory utility in that workspace and launches it under ConPTY. This test uses the Python interpreter that runs the smoke script and does not require provider access. It checks that saved environment values stay hidden, in-place approval can be cancelled and retried, and the file size measured in a disposable directory reaches the agent drawer, read-only log, report and combined summary. When WebGL is available it records frames rendered during an eight-second walkthrough. It closes the scene, disconnects Playwright and waits for the worker to exit before reading desktop memory. It writes private screenshots and a JSON result when a capture directory is supplied.

A run on a development PC only describes that PC. Separately verify actual provider login, installation, cancellation, microphone input and output, native file dialogs, and tray behavior on a clean Windows installation. The automation leaves the microphone closed and does not supply credentials or approve paid work.

## Process and repository safeguards

The Windows tests use real console processes to check streamed output, exit status, and termination of a running grandchild. Two additional opt-in tests cover a live public GitHub version check and a disposable Windows Credential Manager entry.

```powershell
cargo test --locked --manifest-path src-tauri/Cargo.toml -- --ignored
```

Orchestrator disables [Git hooks per invocation](https://git-scm.com/docs/git-config#Documentation/git-config.txt-corehooksPath) and overrides [clean, smudge and process filters](https://git-scm.com/docs/gitattributes) in the effective repository configuration. The tests install disposable marker hooks and filters to verify inspection, checkout and review leave them inactive. Files such as Git LFS pointers may remain unexpanded. Review them in Git before applying changes. Agents and approved project build or test commands run separately, so only run tools in projects you trust.
