# CLI adapter references

Discovery checks absolute PATH entries only. A detected version means the local
program answered `--version`. It says nothing about account access, model
availability or permission to edit files. Run the connection test separately.

| Executable | Default template | Evidence for this build |
| --- | --- | --- |
| Codex | `codex exec --sandbox workspace-write {prompt}` | Local `codex --help`, `codex exec --help`, version `codex-cli 0.178.0`. [Install](https://developers.openai.com/codex/cli/) |
| Claude Code | `claude -p {prompt}` | [Claude CLI reference](https://code.claude.com/docs/en/cli-reference). Untested on this machine. |
| Gemini CLI | `gemini -p {prompt}` | [Gemini headless mode](https://geminicli.com/docs/cli/tutorials/automation/). Untested on this machine. |
| OpenCode | `opencode run {prompt}` | [OpenCode automation](https://opencode.ai/docs/cli). Untested on this machine. |
| Aider | `aider --no-auto-commits --message {prompt}` | [Aider scripting](https://aider.chat/docs/scripting.html) and [options](https://aider.chat/docs/config/options.html). Untested on this machine. |
| Antigravity | `agy --print {prompt}` | Local `agy --help`, version `1.5.31`. [Install](https://antigravity.google/docs/getting-started/?tab=cli) |
| Grok Build | `grok -p {prompt}` | [Grok headless scripting](https://docs.grok.com/build/cli/headless-scripting). Untested on this machine. |

These commands use the provider's existing local login and permissions. Run
`--help` again after upgrades. For Codex also check `codex exec --help`.
Some agents expect a trusted Git repository or prior interactive sign-in.
The Grok template targets the official `grok` command. Unrelated third-party
binaries can have the same name, so check the resolved path before running.

## Command templates

Enter one command line. Quote paths with spaces. Include `{prompt}` exactly
once, as its own argument. The optional `{cwd}` argument expands to the run's
working directory. For example, a Python CLI that takes a project and prompt
could use `python "C:\My tools\review.py" --project {cwd} {prompt}`.

The launcher splits the template before substitution, keeping multiline
prompts together. A leading dash in a prompt gets a space prefix to prevent
option parsing. There is no shell expansion or redirection.

On Windows, specify a native `.exe` or name the interpreter before a script.
Standard npm-generated Node wrappers are resolved to `node.exe` and the
package script. Other batch wrappers and direct command shells are refused.
Only use trusted command templates, executables and scripts. An interpreter
can run arbitrary code with your permissions.
