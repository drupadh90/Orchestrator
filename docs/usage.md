# Working with agents

## First task

1. In **Agents**, check the executable path. Choose **Rescan PATH** for version and login probes. Sign in using the CLI's own tools first. **Connect / Test** sends `Reply with exactly: OK` for ordinary CLI tools and can use provider credits. See [adapter setup](adapters.md) for installation, T3 registration, protocols and remote access checks. A detected program still needs to pass this check before it can receive tasks. Open the test log if it fails.
2. Choose **Add project** and select the root of a Git repository with at least one commit. **Projects** shows its branch, local changes and recent commits. Use **Refresh** after making changes outside the app.
3. Open **Chat**, choose a connected agent and send a small request, such as `@codex explain the latest commit`. Press **Enter** to send or **Shift+Enter** to add a line. Open the run to read its output.

**Ctrl+K** opens **Commands**. Search by page, project or active task, then use the arrow keys and Enter. **Esc** closes the palette. Escape closes the current drawer without stopping work. To interrupt an active task, choose it in **Runs**, select **Stop** and confirm. **Disconnect** ends the local wait for a remote service. Check the provider for any work already submitted.

## Team building and voice

The building groups connected tools. Choose a floor for its plan and interior. Select a name to inspect a recent run or assign its display team. **Walkthrough** visits each floor. Settings includes a 2D fallback. A lit office indicates activity in this workspace. The app cannot observe external work after a remote task is submitted.

With a project open and an empty draft, choose **Call Orchestrator** and read the microphone prompt. Speech recognition and synthesis use the installed Windows voices and recognizers. The call ends on inactivity or leaving chat. The transcript is handled like text and may be sent to your configured provider. Never dictate credentials. Use **Mute** or **End call** to stop recording. If speech is unavailable, type the same request.

A cold speech start can take up to a minute. **End call** remains available while the Windows recognizer initializes. Windows reduced-motion preferences also apply to the 3D view. With reduced motion enabled, the tour switches floors without continuous camera movement.

## Directing tasks

| Chat message | Result |
| --- | --- |
| `Tell Codex to review the parser` | Routes to the connected Codex CLI. |
| `@claude find missing tests` | Routes to Claude Code. |
| `@all improve the parser error messages` | Shows a plan and waits for approval before creating one run per connected agent, including API models. Each provider can incur charges. |
| `Explain this codebase` | Offers a choice of agents, or a proposed task to approve from the selected planner. |
| `What did Grok report?` | Summarises stored reports for Grok in the selected project. |
| `Summarise all agent reports from today` | Filters the selected project's reports by the local day. |

The paperclip attaches files and images. The folder button attaches directories. The prompt includes absolute paths, which can disclose private names to a provider. A CLI must have permission to read the referenced files. Chat-only API models receive text and have no local file tools. An [opt-in proposal profile](adapters.md) can return text files for an isolated Git worktree. A request to treat a path as read-only cannot constrain the permissions of an external program.

Both concurrency settings start at one. In **Settings**, adjust **Concurrent runs** for the whole queue and **Runs per agent** for each agent. Save changes. A run needs a free slot under both limits.

## Adding tools

**Agents → Custom agent** accepts a trusted executable, a command template and optional non-secret environment variables. Specify `{prompt}` exactly once as a separate argument. Use `{cwd}` when the tool also expects an explicit folder argument. Quote executable paths containing spaces. Shell pipelines and permission-bypass flags are rejected.

For example, if Claude Code is installed, a custom profile named **Review helper** can use `claude -p {prompt}`. Address it as `@review-helper` after testing. Connecting both this profile and the built-in Claude agent makes `@all` call Claude twice. Check [CLI references](agents.md) before changing a template. **Settings → Agent commands** also lets you edit existing templates.

**Agents → API model** accepts a provider, a distinct agent name and the exact model ID from your provider. Hosted keys go to Windows Credential Manager. A saved key appears masked. Edit the agent to replace or remove it and retest after changes. Ollama needs an existing local service and a model listed by `ollama list`. See [provider contracts](providers.md).

## Planning and coding goals

Choose **Settings → Brain** to switch between rules, a downloaded local model and a connected provider. The [model guide](brain.md) covers download size, approximate memory, external data sharing and verification. Explicit addresses bypass model planning. A failed model request leaves local routing and report summaries available. The API planner can suggest the order of up to three existing reports. The app quotes stored evidence with IDs.

1. In a trusted project, try `Goal: @codex create hello.txt with exactly "Hello Orchestrator"` or `Goal: fix the parser and run pytest`. A file check requires a changed file in the diff. Exact checks also compare its UTF-8 bytes. Provide an objective check if asked for clarification.
2. Read the assignments, reference paths, checks and budget before approving. A new project, a model proposal, multiple workers and executable checks require review in the desktop app. Plans expire after five minutes. Enabling parallel agents applies only to that plan and still respects queue limits.
3. Run only checks you trust. Supported project commands include pytest, npm test or build, Cargo test or build and Go test or build. The engine uses fixed argument lists. Project scripts and tests can run arbitrary code on your machine. Inspect the exact commands shown and decline anything unexpected.
4. Open the run drawer to pause, resume or stop. Pausing stops the current attempt and keeps the checkout. Resuming uses the same checkout and the remaining limits. A repeated failure without progress, a credential or approval request, or an exhausted budget ends the goal. Chat-only workers receive a single question.
5. Review the checks, successive corrections and diff in **Reports**. A unique passing result is recommended when the workers share the same checks. A tie still needs your judgment. Merge, push, keep and discard require separate confirmation.

Defaults are eight attempts per coding worker, eight paid attempts shared across that goal, and a 60-minute deadline. Attempts of unknown cost count against the paid budget. Effort changes require a verified adapter flag. Codex can escalate to high effort. Other workers keep their configured defaults and receive the previous evidence in a revised prompt. A budget counts attempts, not currency, and does not set a spending limit on an external account.

## Reviewing results

Git runs start from the commit selected when you submit the task. Uncommitted changes in the original folder are excluded. Each agent has a separate branch and worktree. External programs retain their own permissions. In a non-Git folder, **Run in place** allows direct edits without an isolated diff. Use one agent at a time there.

Open **Reports** and expand a result to inspect the summary, captured test evidence and changed files. A successful process exit alone says nothing about tests. **Log** opens the terminal tail. **Summarise all reports** covers tasks across projects. **History** searches older runs and reports by task, ID or text.

Choose **Review diff**, or select two or more reports from one task and choose **Compare**. Review changes before confirming any action.

| Action | Effect |
| --- | --- |
| Merge changes | Applies the reviewed tree in a snapshot commit on the original branch. The project must be clean and still at the original commit. |
| Keep this one | Merges the selected version and archives competing reports. Their worktrees remain available. |
| Push branch | Publishes the reviewed snapshot to the run branch on `origin`. Check that remote before confirming. |
| Discard | Removes the isolated worktree, including uncommitted edits. Committed branch history remains. |

If the review changes, reload the diff and review again. A saved read-only diff cannot approve actions. Large patches, links, ignored files or staged changes can restrict available actions. Inspect the run directory shown in **Log** with Git if manual review is required.

## Local data and transfers

The folder shown under **Settings → Local data and updates** contains the workspace database, logs, checks and worktrees. Logs may contain code or sensitive CLI output. The terminal shows a bounded tail. Look in `logs` for the recorded output of a run. **Switch folder** opens an empty local directory or a recognised workspace without moving data. Finish active tasks first. Keep the folder outside project repositories. Windows credentials are scoped by provider and agent ID and may be reused across workspaces under the same Windows login.

**Export** needs a new JSON filename. It includes theme, concurrency and configured agent metadata. It excludes keys, environment values, project history and the selected planner. Never embed secrets in commands or names. Only **Import** files you trust, since imported commands can execute programs. Import replaces matching agent settings, resets their connection status and selects rules only. Recheck commands and restore any necessary non-secret variables before testing.

This minimal configuration changes the theme and queue limits without adding agents.

```json
{
  "version": 1,
  "settings": { "theme": "dark", "concurrency": 1, "perAgent": 1 },
  "agents": []
}
```

**View releases** opens the GitHub release page. Verify the installer against the published checksum before running it.
