<p align="center"><img src="src/mark.svg" width="68" alt=""></p>
<h1 align="center">Orchestrator</h1>
<p align="center"><strong>One control room for all your AI coding agents.</strong></p>
<p align="center"><a href="https://github.com/drupadh90/Orchestrator/releases/latest/download/Orchestrator-Setup.exe"><img src="docs/download.svg" alt="Download the Windows installer" width="224"></a></p>
<p align="center">Windows 10/11 x64 · Git · At least one coding-agent CLI or API key</p>
<p align="center"><a href="https://github.com/drupadh90/Orchestrator/releases/latest/download/Orchestrator-Portable.exe">Download portable .exe</a> · <a href="https://github.com/drupadh90/Orchestrator/releases/latest/download/SHA256SUMS.txt">SHA256SUMS.txt</a></p>

**Install with PowerShell** · Review [install.ps1](install.ps1) before running this command. It checks the latest installer against the published SHA256 before opening setup.

```powershell
irm https://raw.githubusercontent.com/drupadh90/Orchestrator/main/install.ps1 | iex
```

Ask your coding agents to solve the same problem. Open the reports side by side, check the changes and decide what to keep. Orchestrator brings CLI tools and text models into one local Windows workspace.

**Windows x64 · MIT · Local-first · No Orchestrator account, cloud backend or telemetry**

## Demo

**TODO for the maintainer · Comparison screenshot**

1. Create a disposable Git repository with a committed sample function and test. Connect two coding CLIs that can edit files. Use a workspace with no private projects or credentials visible.
2. Send `@all add input validation and run the tests`. After both runs finish, open **Reports**, select both reports and choose **Compare**.
3. Maximise the window and check that both diffs are visible and no private paths or prompts appear. Capture the window with Snipping Tool. Save the PNG as `docs/compare.png` and replace these steps with `![Two agent diffs side by side](docs/compare.png)`.

**TODO for the maintainer · Demo GIF** — Record that same task from submission through comparison. Trim idle time, save as `docs/demo.gif` and replace this line with `![Submit a task and compare two runs](docs/demo.gif)`.

## Download

Choose **Orchestrator-Setup.exe** for a per-user installation or **Orchestrator-Portable.exe** to run without installation. Both include the Python worker and use Windows WebView2. Install [Git for Windows](https://git-scm.com/downloads/win) and your preferred CLI separately. The portable launcher extracts its payload temporarily. Your workspace persists in local app data.

For manual verification, run `Get-FileHash .\Orchestrator-Setup.exe -Algorithm SHA256` in your download folder, substituting the portable filename if needed. Match the entire hash against the corresponding line in **SHA256SUMS.txt** from the [same release](https://github.com/drupadh90/Orchestrator/releases/latest). Stop if the hashes differ. Older releases may only have versioned assets. The direct links and script require a release with the stable filenames above.

**Unsigned builds** may trigger Microsoft Defender SmartScreen. Verify the source and checksum first. If you trust the file and see **Windows protected your PC**, select **More info**, check the filename, then choose **Run anyway**. If Windows policy blocks it, contact your administrator. [Microsoft's guidance](https://learn.microsoft.com/en-us/windows/apps/package-and-deploy/publish-first-app)

## First task

1. Open **Agents**. Check the detected executable path and version. Sign in with the CLI's own tools, then click **Connect / Test**. This checks access or sends a short prompt. Provider charges may apply.
2. Click **Add project** and select a Git repository root with at least one commit. The project view shows the current branch, changes and recent commits.
3. Send `@codex review the latest commit` in **Chat**, substituting your connected agent. Open the run for its live log, then review **Reports**.

Use **Ctrl+K** for commands, **Enter** to send, **Shift+Enter** for a newline and **Esc** to stop a focused run. The default queue allows one active run overall and one per agent. Both limits are adjustable in Settings.

## Direct the work

| Try this | What happens |
| --- | --- |
| `@claude review the auth code` | Sends the task to the named connected agent. |
| `Tell Codex to build a landing page` | Routes by name. Attach files, images or folders to include their absolute paths. |
| `@all implement the new filter` | Gives every connected agent the same task. Each Git run starts on a separate branch from the same commit. |
| `What did Grok report?` | Summarises stored reports for that agent in the selected project. |
| `Summarise all agent reports from today` | Builds a digest for the local day. **Reports → Summarise all reports** covers all projects. |
| `Fix the empty state` | Asks you to choose an agent. Optional Smart Mode suggests a task and agent for your approval. |

The built-in router and local digest need no API key. **Settings → Smart Mode** can use a tested API model or Ollama to propose routing and suggest which reports to inspect first. The digest quotes stored reports with their run IDs. The selected conductor receives ambiguous prompts or report excerpts. Hosted agents and conductors have their own pricing, privacy terms and account requirements.

## Agent support

See the [agent support matrix](docs/agents.md) for official interfaces, authentication, install links and verification status. A simulated test checks the adapter against a fixture. A live test exercises an actual installed tool. Check the entry for your agent before relying on a workflow.

Use the [adapter guide](docs/adapters.md) to add a CLI profile, an OpenAI-compatible endpoint, a webhook, or an isolated file proposal model. See [protocols](docs/protocols.md) for MCP and ACP, including the optional local MCP server. [Local verification](docs/verification-0.2.0.md) distinguishes live outcomes from simulated responses.

Edit a CLI command under **Settings → Agent commands** or connect a custom executable. **Chat-only API models** return text and cannot edit local files. Only explicitly configured file proposals and file-capable local tools can write inside an isolated checkout. See the [provider contracts](docs/providers.md) and [usage guide](docs/usage.md).

## Review and safety

- Git runs use `orchestrator/<agent>/<task-id>` worktrees. Uncommitted changes in the original checkout stay there. A non-Git project needs explicit approval for a single-agent in-place run. Those edits have no isolation or automatic undo.
- Each completed run gets a report with recorded status, duration, changed files, diff statistics, test evidence and an answer or labelled terminal excerpt. A successful process exit alone does not establish that tests passed.
- Select two or more reports for the same task and choose **Compare**. **Keep this one** applies the reviewed tree as a snapshot commit and archives the other reports after confirmation. Their worktrees remain. Merge requires a clean original checkout on the submitted branch and commit.
- Push, merge and discard each require a fresh review and explicit confirmation. Push targets the run branch on `origin`. Discard removes the isolated worktree, including uncommitted edits. Committed branch history remains. Patches over 1 MiB, unsafe links and other ambiguous Git states require manual review in Git.
- Worktrees separate edits. They do not sandbox external tools. A CLI can use its own permissions, network and credentials. Only use trusted agents, projects and configuration files. Reference paths can disclose local names to providers.
- API credentials are stored through Rust in Windows Credential Manager. The Python worker receives them in memory for model requests. Configuration exports omit keys and environment values. Never put secrets in commands, prompts or custom environment fields. External CLI output can contain sensitive information.
- SQLite history and full logs live under `%LOCALAPPDATA%\org.orchestrator.desktop` by default. **Switch folder** opens another workspace and leaves the previous data in place. The UI displays a bounded log tail. The worker shuts down after 60 seconds of inactivity. Minimise to release the main webview and reopen from the tray.

## Build from source

Use Windows x64 with stable Rust, the [Tauri Windows prerequisites](https://v2.tauri.app/start/prerequisites/), Git, Node.js 24 or newer and Python 3.12. The recommended CI toolchain is MSVC. The local verification build used Windows GNU Rust with MinGW-w64 GCC.

```powershell
py -3.12 -m venv .venv
$env:Path = "$PWD\.venv\Scripts;$env:Path"
python -m pip install -r requirements-build.txt
npm.cmd ci
npm.cmd run dev
```

After closing the development window, run the tests and generate the release pair.

```powershell
python -m pytest -q
npm.cmd test
npm.cmd run package
cargo test --locked --manifest-path src-tauri/Cargo.toml
python scripts/checksums.py --check
python scripts/smoke.py release/Orchestrator-Portable.exe --idle
```

The build puts both executables in `release\`. The Tauri shell embeds the Preact UI and supervises the frozen Python 3.12 worker over [stdio JSON-RPC](docs/ipc.md). Development uses bundled Vite assets without a local server. Restart after edits. The runtime display name comes from `productName` in `src-tauri/tauri.conf.json`. See [testing](docs/testing.md), [release instructions](docs/releasing.md) and [measured results](docs/verification-0.2.0.md).

## FAQ

**Can it control web-only bots?** No. Use a provider API or an installed CLI that accepts a prompt non-interactively.

**Does it need a subscription?** Orchestrator has no paid tier. Each tool may require its own subscription or API key. A local Ollama model can run offline if you already have it installed.

**Why is an agent missing?** Check its PATH entry, restart the app if PATH changed and click **Rescan PATH**. For other tools, use **Custom agent** with a direct executable, a separate `{prompt}` argument and optionally `{cwd}`.

**How are updates delivered?** A configured build checks for signed releases on request. You review the version before download and installation. Builds without an update signing key and feed use manual downloads.

## Roadmap

- Add provider-specific structured final-answer and test parsers.
- Expand platform coverage and test more real CLI versions.
- Add Authenticode signing and repeatable low-memory benchmarks on clean Windows images.

[Contributions](CONTRIBUTING.md) are welcome. This project is released under the [MIT License](LICENSE). See the [changelog](CHANGELOG.md) and [code of conduct](CODE_OF_CONDUCT.md).
