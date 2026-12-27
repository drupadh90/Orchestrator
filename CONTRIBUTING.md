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

## Add an agent in 15 minutes

1. Copy [adapters/agy.json](adapters/agy.json) to a new lowercase filename. Use the same unique ID in the JSON. Reserve `all` for broadcast. Set the name, aliases, real install link and the date you checked the official source. Start at `untested`.
2. Check installed `--help`, version and subcommand help, or use an official reference. Supply the exact noninteractive command. Keep `{prompt}`, `{cwd}` and `{model}` as separate arguments. Never grant permissions, paste a key or invoke a shell. Leave version and install arrays empty when no safe commands are documented.
3. Follow [the adapter guide](docs/adapters.md) and [schema](engine/adapter.schema.json). Only list demonstrated capabilities. For a GUI-only product, record what you checked and why no safe route is available. Do not add a pretend command.
4. The [fixture suite](tests/test_adapter_fixtures.py) automatically discovers CLI and ACP manifests. Extend [the fake process](tests/fixtures/adapter_cli.py) for a new output shape and assert successful streaming, Stop, nonzero exit, final evidence and literal argument handling. Test the alias and any new transport. Keep paid requests out of automated tests.
5. Run the commands below. Use `tested-fake` only after the offline fixtures pass. For `tested-live`, verify the requested bytes in a disposable Git worktree, inspect the original checkout and record the version and result. Regenerate the table and open a pull request with your official source, fixture results, limitations and a redacted example.

```powershell
python scripts/agents.py
python -m pytest -q tests/test_adapter_fixtures.py tests/test_registry.py
python scripts/agents.py --check
```

Test a personal command without recompiling by placing a manifest in the active data folder's `adapters` subfolder and selecting **Rescan PATH**. For that folder leave `install` and `login` empty.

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
