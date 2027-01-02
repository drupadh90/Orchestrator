Orchestrator is a local Windows desktop app for running coding agents in isolated Git worktrees. Review reports and diffs side by side, then choose which changes to keep.

## Changes in 0.4.0

- Explore a live 3D cutaway of your teams, inspect tasks and open their logs. A 2D view is available in Settings.
- Speak with installed Windows speech services. Transcripts use your selected planner. Review voice tasks before starting work.
- Install a pinned, checksum-verified Codex package inside the app workspace. Inspect bot support and test model endpoints before saving.
- Pause or resume verified local brain downloads, inspect runtime failures and repair the Windows runtime. Local models remain optional.
- Review goal retries and delivery receipts, cancel pending chat and browse older reports. Stop and disconnect now require confirmation.
- Check GitHub for updates from Settings. The app never silently installs a release.

## Fixes in this release

- A goal can switch to a second worker after two failures if you approved that worker in the plan. Both workers share the checkout, iteration limit and budget.
- Chat shows a redacted diagnostic when planning fails. Provider evaluations now supply a cancellation token for each request.
- Repair rechecks an installed model. A partial download that fails its checksum moves to quarantine so the next attempt starts fresh.
- A missing workspace pointer triggers a warning for older workspaces. Damaged reports no longer prevent you from reading other runs.
- Push ignores repository-supplied Git credential helpers and SSH commands. Codex now labels its pinned reinstall explicitly.
- Grok Bot and ChatGPT Dots show when only fixtures have been tested. A Dots subscription check leaves replies unverified.

**Not tested in this release** — managed Codex login and a live edit, live Grok Bot and ChatGPT Dots replies, physical microphone capture, audible text-to-speech, tray behavior and a model download on the owner's laptop.

## Planning and verification

Start with rules only or choose a [local model](https://github.com/drupadh90/Orchestrator/blob/main/docs/brain.md) in Settings. Model downloads are separate. Review proposed tasks and project checks before running them. Hosted planners and agents can receive private data and incur charges. The [live results](https://github.com/drupadh90/Orchestrator/blob/main/docs/live-results.md) cover the Codex sandbox change and current bot limitations.

All three model tiers passed the [Windows pause, resume and checksum trials](https://github.com/drupadh90/Orchestrator/actions/runs/52706462715). On 17 held-out routing requests, Low-end selected the expected action and agents 9 times, Balanced 11 and Performance 12. Use explicit agent names for important tasks.

The [recorded comparison](https://github.com/drupadh90/Orchestrator/blob/main/docs/demo.md) shows two local inventory commands running the sample tests in separate worktrees and producing different diffs. It uses no provider accounts.

## Which file should I download?

- **Orchestrator-Setup.exe** installs the app for your Windows account. Choose this for everyday use.
- **Orchestrator-Portable.exe** runs from a temporary folder without installation. Your settings and history persist in local app data.

Use Windows 10 or 11 x64 with Git and at least one coding-agent CLI or API key. Both files include the Python worker and use the Windows WebView2 runtime.

## Install the latest stable build with PowerShell

Review the [installer script](https://github.com/drupadh90/Orchestrator/blob/main/install.ps1) before running it. The script checks the installer against the published checksum before opening setup.

```powershell
irm https://raw.githubusercontent.com/drupadh90/Orchestrator/main/install.ps1 | iex
```

## Verify your download

Download **SHA256SUMS.txt** from this release. Run `Get-FileHash .\Orchestrator-Setup.exe -Algorithm SHA256` in the download folder, substituting the portable filename if needed. Match the entire hash against the line for your file. If it differs, stop and discard the download.

These builds are unsigned. If SmartScreen displays **Windows protected your PC**, verify the source, filename and checksum. If you trust the download, choose **More info** and **Run anyway**. If your administrator blocks the app, contact them.

## Connect your agents

Start with an installed CLI such as Codex, Claude Code or Gemini CLI, a custom command, or a chat-only API model. CLI tools use their own login. See the [support matrix](https://github.com/drupadh90/Orchestrator/blob/main/docs/agents.md) for verification levels and interface limits, and the [changelog](https://github.com/drupadh90/Orchestrator/blob/main/CHANGELOG.md) for changes in this release.
