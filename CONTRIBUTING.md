# Contributing to Orchestrator

Start with a small, reproducible example. Use a disposable Git repository with
one commit when testing runs. Keep API keys, private paths, prompts and
unredacted agent logs out of issues and pull requests.

## Run a local build

Use Windows with Git, Python 3.12, a current Node.js LTS, stable Rust, Windows
C++ build tools and WebView2. Run these commands in PowerShell at the repository
root. Prepending the virtual environment to PATH affects only this session.

```powershell
py -3.12 -m venv .venv
$env:Path = "$PWD\.venv\Scripts;$env:Path"
python -m pip install -r requirements-build.txt
npm.cmd ci
npm.cmd run dev
```

Restart the app after changes. The development command freezes the Python
worker, builds the frontend and starts Tauri without a watcher.

## Add a CLI adapter

1. Check the executable's `--version`, `--help` and any subcommand help. Find
   the official installation page. If the CLI is unavailable, use its official
   reference and mark the adapter untested in [the support table](README.md)
   and [adapter notes](docs/agents.md).
2. Add an entry to `CATALOG` in [engine/agents.py](engine/agents.py). The key
   is the lowercase executable name on PATH and becomes the chat handle. The
   tuple contains the display name, command template and official HTTPS
   installation URL. Check for collisions with existing handles and `all`.
3. Use a noninteractive, single-turn command. Put `{prompt}` in a separate
   argument exactly once. Include `{cwd}` only when the tool needs an explicit
   path. Keep normal sandbox and approval settings. Never interpolate user
   text into shell commands or place credentials in a template.
4. Extend the fake CLI cases in [tests/test_agents.py](tests/test_agents.py).
   Assert exact arguments for a multiline task, quoting, a leading dash and
   paths with spaces. Cover a missing binary and a nonzero exit. If the agent
   has a separate final-answer file, handle it in [engine/runs.py](engine/runs.py)
   and add report evidence tests. Add routing cases for names or aliases.
5. Run the checks below. For a live check, choose **Agents → Connect / Test**
   with a local account you control. This sends a short prompt and may incur
   provider charges. Record the CLI version and actual outcome separately from
   automated test results. Automated adapter tests must never call paid APIs.

Keep task routing, queueing and reports in Python. Rust owns the process tree,
terminal, desktop integration and keychain. Preact owns presentation. Update
[the protocol](docs/ipc.md) and both validators if the wire format changes.

## Check your changes

```powershell
python -m pytest -q
npm.cmd test
npm.cmd run build
python scripts/freeze.py
cargo test --manifest-path src-tauri/Cargo.toml
```

For packaging changes, run `npm.cmd run package` and launch both artifacts in
`release\`. Report the OS, architecture, first-launch time and app memory
before and after the 60-second worker timeout. Count the WebView2 processes
with the shell and report agent processes separately.

Keep changes focused and include regression tests. For each new dependency,
explain in the PR or commit why it is needed, whether it ships to users, and
its measured effects on idle memory and installer size. Commit the matching
lockfile. Contributions use the [MIT license](LICENSE). Follow the
[code of conduct](CODE_OF_CONDUCT.md).
