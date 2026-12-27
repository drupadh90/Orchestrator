# Working with agents

## First task

1. In **Agents**, check the path and version of an installed CLI. Sign in using the CLI's own tools first. **Connect / Test** sends `Reply with exactly: OK` for ordinary CLI tools and can use provider credits. See [adapter setup](adapters.md) for installation, T3 registration, protocols and remote access checks. A detected program still needs to pass this check before it can receive tasks. Open the test log if it fails.
2. Choose **Add project** and select the root of a Git repository with at least one commit. **Projects** shows its branch, local changes and recent commits. Use **Refresh** after making changes outside the app.
3. Open **Chat**, choose a connected agent and send a small request, such as `@codex explain the latest commit`. Press **Enter** to send or **Shift+Enter** to add a line. Open the run to read its output.

**Ctrl+K** opens **Commands**. Search by page, project or active task, then use the arrow keys and Enter. **Esc** closes the palette. In an active run drawer, Esc stops that run. With no dialog open, Esc can stop the only running task. If several are running, choose the one to stop in **Runs**.

## Directing tasks

| Chat message | Result |
| --- | --- |
| `Tell Codex to review the parser` | Routes to the connected Codex CLI. |
| `@claude find missing tests` | Routes to Claude Code. |
| `@all improve the parser error messages` | Creates one run per connected agent, including API models. Each provider can incur charges. |
| `Explain this codebase` | Offers a choice of agents, or a suggested task to approve in Smart Mode. |
| `What did Grok report?` | Summarises stored reports for Grok in the selected project. |
| `Summarise all agent reports from today` | Filters the selected project's reports by the local day. |

The paperclip attaches files and images. The folder button attaches directories. The prompt includes absolute paths, which can disclose private names to a provider. A CLI must have permission to read the referenced files. Chat-only API models receive text and have no local file tools. An [opt-in proposal profile](adapters.md) can return text files for an isolated Git worktree. A request to treat a path as read-only cannot constrain the permissions of an external program.

Both concurrency settings start at one. In **Settings**, adjust **Concurrent runs** for the whole queue and **Runs per agent** for each agent. Save changes. A run needs a free slot under both limits.

## Adding tools

**Agents → Custom agent** accepts a trusted executable, a command template and optional non-secret environment variables. Specify `{prompt}` exactly once as a separate argument. Use `{cwd}` when the tool also expects an explicit folder argument. Quote executable paths containing spaces. Shell pipelines and permission-bypass flags are rejected.

For example, if Claude Code is installed, a custom profile named **Review helper** can use `claude -p {prompt}`. Address it as `@review-helper` after testing. Connecting both this profile and the built-in Claude agent makes `@all` call Claude twice. Check [CLI references](agents.md) before changing a template. **Settings → Agent commands** also lets you edit existing templates.

**Agents → API model** accepts a provider, a distinct agent name and the exact model ID from your provider. Hosted keys go to Windows Credential Manager. A saved key appears masked. Edit the agent to replace or remove it and retest after changes. Ollama needs an existing local service and a model listed by `ollama list`. See [provider contracts](providers.md).

**Settings → Smart Mode** is optional. Select a tested model and save. The conductor receives ambiguous requests, available agent IDs and report excerpts. It may suggest up to three report IDs to review first. Orchestrator quotes the stored text and shows the local digest. Unknown IDs or an invalid response fall back to the digest. Review and edit proposed tasks before sending. Choose **Off · Local rules** to use quick picks and the local digest. Direct requests still use the selected agent's own provider.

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

**Export** needs a new JSON filename. It includes theme, concurrency and configured agent metadata. It excludes keys, environment values, project history and the Smart Mode selection. Never embed secrets in commands or names. Only **Import** files you trust, since imported commands can execute programs. Import replaces matching agent settings, resets their connection status and turns Smart Mode off. Recheck commands and restore any necessary non-secret variables before testing.

This minimal configuration changes the theme and queue limits without adding agents.

```json
{
  "version": 1,
  "settings": { "theme": "dark", "concurrency": 1, "perAgent": 1 },
  "agents": []
}
```

**Check for updates** is user-initiated. A build without a signed update channel reports that limitation. For configured channels, review the offered version before choosing **Install update**.
