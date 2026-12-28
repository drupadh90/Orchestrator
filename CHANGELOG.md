# Changelog

This project follows semantic versioning. Changes are grouped by release.

## 0.3.0 · Unreleased

- Added local Qwen3 tiers and opt-in provider planning with structured actions, report citations and plan review. Downloads are separate from the installer.
- Added isolated coding goals with explicit acceptance checks, bounded retries, progress, pause, stop and per-attempt evidence. Chat-only bots receive one request.
- Fixed Codex edits on the tested Windows machine. Startup checks PATH without launching CLIs. Manual version probes run one at a time.
- Added an optional ChatGPT Dots bridge and a submission-only Grok Bot webhook. Both await live verification. Claude Duet remains unsupported.
- Checked six compatible API presets against loopback fixtures. Added a script to capture a real two-agent comparison.
- Removed the unconfigured automatic updater. Updates use the manual release link and SHA256 verification.

## 0.2.0

- Fixed Git discovery on filesystems where the parent search stops at a mount point. Broken repository markers still fail closed.
- Validated JSON adapters, background detection with a 15-minute cache, aliases, name suggestions and confirmed install commands.
- ACP and MCP clients, an opt-in MCP server, compatible chat providers, HTTP streaming, Suparagent and reviewed Copilot and Jules submissions.
- Report summaries cite stored runs. Smart Mode can prioritize existing IDs. T3 Code project registration requires confirmation.
- Opt-in model text file proposals use isolated Git worktrees with the same review and merge checks.
- Stable setup and portable filenames, SHA256 checksums and a PowerShell installer that verifies the download before opening setup.
- A release notes template, direct download links and an agent support matrix.

## 0.1.1

The first published Windows packages use the Orchestrator name. The 0.1.0
workflow stopped during the Windows process test before publication.

### Fixed

- The process test starts an isolated Python helper on headless Windows
  runners and waits for the exact child process to exit after Stop.

## 0.1.0

Initial Windows release.

### Added

- Local CLI discovery, editable command templates, custom agents and connection
  checks. See [adapter notes](docs/agents.md) for verification status.
- Text model connections for OpenAI, Anthropic, xAI, Gemini, OpenRouter and
  Ollama. Hosted API credentials use Windows Credential Manager.
- Project selection, orchestrator chat, path attachments, explicit agent
  routing and optional Smart Mode.
- A task queue with global and per-agent limits, isolated Git worktrees,
  streamed terminal output, cancellation and process memory measurements.
- Run reports, local digests, side-by-side comparisons and confirmation gates
  for merging, pushing and discarding changes.
- Searchable SQLite history, workspace switching, theme preferences and
  configuration transfer without API keys or environment values.
- Windows setup and portable build targets with a bundled Python worker.
