# Configure an agent

Start with the [generated matrix](agents.md). Each row links to the manifest used for discovery and the official interface checked. A profile describes one route into a product. For example, the Grok CLI and xAI's text endpoint have different credentials and capabilities.

## Find or install a CLI

1. Open **Agents**. The first workspace reply can arrive before discovery finishes. A scan checks absolute PATH entries and a short list of known directories including npm, pipx, uv, the local programs folders and Program Files. A result stays cached for 15 minutes, or until **Rescan PATH**. No background timer continuously scans your machine.
2. Check the path. Executables such as `q` may refer to unrelated products. **Detected** means the executable was found. **Needs login** appears only after an explicit signed-out response from an available official probe. A version alone never connects a tool. Sign in through its own client.
3. Click **Install** for a missing program. If a reviewed direct package-manager command exists, inspect its arguments, executable and source URL in the native dialog. Cancel leaves the system alone. Approval expires after two minutes and can be used once. The queue starts the installer in a fresh directory and streams output into the existing run viewer. Stop interrupts the process tree but cannot undo a partial install. When only manual steps are documented, the button opens the official instructions. Use those instructions if the prerequisite package manager is missing. Restart after system PATH changes.
4. **Connect / Test** runs a short prompt for CLI and text model connections. Sign-in, indexing and ordinary provider fees may apply. For plain CLI output the final nonblank line must be exactly `OK`. A trailing progress message or an approval prompt can prevent connection. MCP discovers tools without invoking them. Copilot, Jules and Suparagent check read access. A webhook must accept a test task and return `OK`.

**T3 Code** needs a running server configured for local execution. Before a connection check or a new task, you must approve `t3 project add {cwd}`. It registers the new test folder or project worktree in T3. Only successful registration starts the thread. The entry remains in T3 until you manage it there. Stop ends the waiting CLI. Check the server before discarding a worktree. A changed custom command does not inherit the registration step.

Only connected profiles participate in `@all`. Use an exact ID to disambiguate names and aliases. Examples include `@codex review the changes`, `ask claude review this`, `tell T3 Code to explain this`, and `@deepseek explain the diff` after configuring a DeepSeek model. The default limit is one active run in total and one per agent. A prompt, attached path or repository may identify private information. Worktrees isolate files, but cannot restrict the provider's own network and login privileges.

## Add or change a profile without rebuilding

Open the **data folder** shown in Settings. Create a subfolder named `adapters` there. By default this is `%LOCALAPPDATA%\org.orchestrator.desktop\adapters`. Each UTF-8 JSON file must be at most 64 KiB and match the [schema](../engine/adapter.schema.json). Only use manifests from trusted sources. A rescan can execute the configured program's version check. Program execution is not sandboxed by a manifest.

For an example, copy [the Antigravity profile](../adapters/agy.json), change the ID, name and aliases to unused values, and save it under the new ID. Keep `install` and `login` empty and omit `register` in personal files. Use an empty version array or exactly `["program", "--version"]`. Choose **Rescan PATH** after current runs finish. Invalid or conflicting files appear as errors in the list. A changed command or endpoint requires a new test. A config export excludes manifest files, environment values and credentials. Back up personal manifest files separately without secrets.

- CLI and custom templates require exactly one separate `{prompt}` argument. `{cwd}` and `{model}` are optional separate arguments. Provide a fixed `model` property for the latter. Quote paths containing spaces. No shell operators, permission bypasses or embedded keys. On Windows use a native executable, supported npm wrapper or an explicit interpreter for a script. Use **Custom agent** for a one-off template.
- Plain output uses `terminal-tail`. A named final summary is preferred. Otherwise the report labels the terminal excerpt. For line-delimited JSON select `stream: jsonl`, `extract: json-field` and `field: answer.text` for a nested string. A missing final field fails the run. The Codex profile uses its documented final-message file.
- [MCP and ACP](protocols.md) use stdio JSON-RPC. Specify the startup command without a prompt. Tasks are sent through the protocol. The optional MCP server is disabled by default and requires a separate per-session allowlist.
- For a service profile, set `kind` to `api`, `http` or `mcp`, add `endpoint`, and supply an empty command template, detect string and version array. Use `auth: api-key` for bearer credentials or `none` for loopback. The existing model editor stores the key in Windows Credential Manager. Edit the JSON to change the endpoint, then rescan and supply the key for that address. Never put a session cookie, password, bearer token or key into a file.

## Text providers

Under **API model** select a native provider and enter a model ID. For **OpenAI compatible** enter a base URL and model separated by a vertical bar in the existing model field. For example, `https://api.groq.com/openai/v1 | your-model`. The worker appends `/chat/completions`. Use **OpenAI compatible (local)** for a keyless server, for example `http://127.0.0.1:1234/v1 | your-model`. Substitute a model served by your deployment. See [provider contracts](providers.md) for the native formats.

These connections are chat-only by default. The API receives the prompt and any paths included in it. It cannot read the referenced files. The provider brain accepts connected text models and supported subscription CLIs. External task routes and file proposal profiles cannot be conductors.

### Opt into file proposals

A personal `api` manifest with the `edit-files` capability explicitly enables text file proposals. Copy this example only after substituting the URL, model and source for your service.

```json
{
  "id": "writer", "name": "Local writer", "aliases": [],
  "kind": "api", "detect": "", "version": [], "install": [],
  "installUrl": "https://lmstudio.ai/docs/developer/openai-compat",
  "auth": "none", "endpoint": "http://127.0.0.1:1234/v1", "model": "your-model",
  "template": "", "stream": "plain", "extract": "response", "cancel": "disconnect",
  "capabilities": ["chat", "edit-files", "reports"],
  "source": "https://lmstudio.ai/docs/developer/openai-compat",
  "checked": "2026-12-27", "status": "untested", "notes": "Personal example"
}
```

After a connection check, send a task such as `@writer create hello.txt containing hello`. Review the service confirmation. Orchestrator asks for a summary and a JSON list of up to 16 complete UTF-8 text files. The model sees no repository contents unless you include them in the prompt. It cannot request deletions, execute commands or edit an in-place folder. Paths must be simple and relative. Hidden paths, traversal, links, binary replacements, changed checkouts and conflicts fail validation. Inspect any partial changes after a filesystem error. **Reports → Review diff** shows the actual files in the private Git worktree. The original checkout stays untouched until you explicitly approve a merge.

## Webhook contract

Choose **HTTP webhook**, supply the full HTTPS URL and use the key field for a bearer credential. Select the local version for a keyless loopback service. Credentials in URLs, redirects, query strings and cleartext non-loopback endpoints are refused. The following is Orchestrator's own contract for a self-hosted service. An arbitrary REST API needs a compatible wrapper.

```json
{"task":"Review the proposed change","id":"a1b2c3d4e5f6","test":false}
```

The worker sends one POST. Reply with `{"result":"Final answer"}` or stream JSON objects as `application/x-ndjson` or `text/event-stream`. Send `{"delta":"progress"}` events, then a final result object. SSE uses a `data:` prefix and a blank line between events. For connection checks handle `test: true` without side effects and return `{"result":"OK"}`. Messages containing `error`, an incomplete stream or a response above 1 MiB fail the run. Stop closes the local connection. It cannot guarantee that a remote operation has stopped.

## Remote coding services

- **Copilot cloud** takes `owner/repository@branch` and a user token authorized for GitHub Agent tasks in the selected repository. The service requires the corresponding GitHub entitlement. Submission disables automatic pull requests. The provider may create a remote branch.
- **Jules** uses the same target format. Link your GitHub repository in Jules, then enter your own Jules API key. Orchestrator resolves the actual linked source and branch, requires plan approval and does not request an automatic PR.
- **Suparagent** takes a trusted server root and a paired script bearer. A run creates a thread, starts a turn and reads server events. Act on permission requests in that service. Stop attempts the server's stop endpoint. Verify the remote state after a disconnect.

Every submission requires a review of the target, including when selected by `@all`. For Copilot and Jules a successful report confirms submission and provides the receipt. It cannot certify remote edits, tests, cancellation or completion. Inspect the remote result at the provider. A local worktree does not isolate a remote agent's own repository. The desktop never auto-merges, pushes or discards local work. See [the matrix](agents.md) for links, authentication and version-specific limitations.
