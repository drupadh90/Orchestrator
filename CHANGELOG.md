# Changelog

This project follows semantic versioning. Changes are grouped by release.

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
