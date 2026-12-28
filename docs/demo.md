# Capture a real comparison

The capture needs two signed-in, file-editing CLIs. The Windows preflight found Codex but could not locate Claude Code. No comparison or recording is included without a successful run by two distinct agents.

## One command

In a Windows PowerShell session at the repository root, use Python 3.12 on PATH, Git, Node.js with npm and Microsoft Edge. Install [Codex](https://github.com/openai/codex) and [Claude Code](https://code.claude.com/docs/en/setup), sign in through their own CLIs, and verify both can edit a fresh Git worktree under their normal sandbox settings. Choose a writable, private scratch folder whose path contains no account names. The project path appears on screen.

```powershell
.\scripts\demo.ps1 -Agents codex,claude -Scratch C:\OrchestratorDemo
```

You can substitute two other distinct built-in, direct coding CLI IDs from the [agent matrix](agents.md). Profiles requiring project registration and protocol-based agents are excluded. The command builds the frontend and installs Playwright, Pillow and pytest into a separate `build/demo-python` environment. These tools are for maintainers only. If the Node dependencies are missing the script runs `npm ci` first.

1. Review the detected executables and versions. Type `APPROVE` to send one connection check to each CLI. Each must return the expected response.
2. Read the plan and type `APPROVE` to send the task. The two checks and two work requests can use provider credits. Project tests execute code from the agents' worktrees under your account. Use a trusted, isolated Windows environment.
3. Inspect `docs/compare.png` and `docs/demo.gif` for private content before publishing. A successful capture replaces existing files of those names. The script never uploads them. The disposable project, its worktrees and logs are removed on exit.

For a seed and PATH check without downloads, browser capture or provider requests, run `.\scripts\demo.ps1 -Preflight -Agents codex,claude -Scratch C:\OrchestratorDemo`. This check does not verify account access.

## What is recorded

The script creates a new Scorecard repository with a failing range test. It sends one request through the rules-only brain, asking both agents to bound a score between 0 and 100. Each gets an isolated checkout and one attempt. A successful capture requires two nonempty diffs limited to `bounds.py`, the original test file in each checkout, an independent passing pytest run per worker and a clean original repository. A missing CLI, failed check or missing diff prevents new images.

The Preact production bundle runs in headless Edge. A local, read-only browser bridge queries the same Python workspace for startup state and diffs. The script handles process launches and operator approvals in the terminal, then captures actual chat, report and comparison states, including a request to summarise the reports. GIF frames omit waiting time. The script does not simulate agent replies, automate a provider interface, capture other windows or invoke merge, push or discard.
