# Compare two isolated changes

[Watch the recording](demo.gif) · [Chat and running tasks](workspace.png) · [Office interior](interior.png)

The included recording follows two custom CLI commands in a disposable Scorecard project. Both receive the same task through rules-only chat.

> @all Document the Python sources in INVENTORY.md and run the project tests.

**Line Counter** counts source lines. **Symbol Index** uses Python’s syntax tree to list top-level functions and classes. Each command writes its own `INVENTORY.md` in a separate Git worktree, then runs pytest. Both tests passed. The original checkout remained clean.

![Comparison of line counts and Python definitions for the same two source files](compare.png)

The [capture script](../scripts/office_demo.py) checks both commands, approves the plan in the disposable workspace and starts their processes in parallel. It requires each report to show only the inventory change and a passing test result before recording the comparison. The compiled frontend runs in headless Edge with a read-only bridge to the Python workspace. The harness supplies process launches and exit events. The GIF condenses waiting time. This exercise covers local command execution, worktree isolation and report review. It uses no hosted provider, signed-in CLI or packaged desktop window.

## Reproduce the local demo

Start in the repository root on Windows with Git, Edge, Python 3.12, pytest, Pillow, Playwright and the built frontend already present. Use an existing writable scratch folder outside your home directory. The following example directs screenshots and the GIF to a separate output folder for review.

```powershell
python scripts/office_demo.py --scratch D:\OrchestratorDemo --out D:\OrchestratorDemo\captures
```

The script uses a temporary workspace under the scratch folder and leaves the captures in the output folder. Check for private paths before sharing. It never uploads the images.

## Optional comparison with two coding providers

The separate [provider capture](../scripts/demo.ps1) requires two authenticated coding CLIs. It may download development packages, run project code and use provider credits. The included local recording did not use this procedure.

In a Windows PowerShell session at the repository root, use Python 3.12 on PATH, Git, Node.js with npm and Microsoft Edge. Install [Codex](https://github.com/openai/codex) and [Claude Code](https://code.claude.com/docs/en/setup), sign in through their own CLIs, and verify both can edit a fresh Git worktree under their normal sandbox settings. Choose a writable, private scratch folder whose path contains no account names. The project path appears on screen.

```powershell
.\scripts\demo.ps1 -Agents codex,claude -Scratch C:\OrchestratorDemo
```

You can substitute two other distinct built-in, direct coding CLI IDs from the [agent matrix](agents.md). Profiles requiring project registration and protocol-based agents are excluded. The command builds the frontend and installs Playwright, Pillow and pytest into a separate `build/demo-python` environment. These tools are for maintainers only. If the Node dependencies are missing the script runs `npm ci` first.

1. Review the detected executables and versions. Type `APPROVE` to send one connection check to each CLI. Each must return the expected response.
2. Read the plan and type `APPROVE` to send the task. The two checks and two work requests can use provider credits. Project tests execute code from the agents' worktrees under your account. Use a trusted, isolated Windows environment.
3. Inspect `docs/compare.png` and `docs/demo.gif` for private content before publishing. A successful capture replaces existing files of those names. The script never uploads them. The disposable project, its worktrees and logs are removed on exit.

For a seed and PATH check without downloads, browser capture or provider requests, run `.\scripts\demo.ps1 -Preflight -Agents codex,claude -Scratch C:\OrchestratorDemo`. This check does not verify account access.

### What the provider script records

The script creates a new Scorecard repository with a failing range test. It sends one request through the rules-only brain, asking both agents to bound a score between 0 and 100. Each gets an isolated checkout and one attempt. A successful capture requires two nonempty diffs limited to `bounds.py`, the original test file in each checkout, an independent passing pytest run per worker and a clean original repository. A missing CLI, failed check or missing diff prevents new images.

The Preact production bundle runs in headless Edge. A local, read-only browser bridge queries the same Python workspace for startup state and diffs. The script handles process launches and operator approvals in the terminal, then captures actual chat, report and comparison states, including a request to summarise the reports. GIF frames omit waiting time. The script does not simulate agent replies, automate a provider interface, capture other windows or invoke merge, push or discard.
