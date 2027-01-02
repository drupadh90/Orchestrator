# Configure an agent

Start with the [generated matrix](agents.md). Each row links to the manifest used for discovery and the official interface checked. A profile describes one route into a product. For example, the Grok CLI and xAI's text endpoint have different credentials and capabilities.

## Find or install a CLI

1. Open **Agents**. The first workspace reply can arrive before discovery finishes. A scan checks absolute PATH entries and a short list of known directories including npm, pipx, uv, the local programs folders and Program Files. Successful scans stay cached for up to 15 minutes. Failed scans can be retried on the next refresh after two seconds. **Rescan PATH** refreshes immediately and runs product and login probes. No background timer continuously scans your machine.
2. Check the path. Executables such as `q` may refer to unrelated products. **Detected** means the executable was found. **Needs login** appears only after an explicit signed-out response from an available official probe. A version alone never connects a tool. Sign in through its own client.
3. For Codex, see the managed installation below. Other profiles offer **Install** or **Guide** for a missing program. If a reviewed direct package-manager command exists, inspect its arguments, executable and source URL in the native dialog. Cancel leaves the system alone. Approval expires after two minutes and can be used once. The queue starts the installer in a fresh directory and streams output into the existing run viewer. Stop interrupts the process tree but cannot undo a partial install. When only manual steps are documented, the button opens the official instructions. Use those instructions if the prerequisite package manager is missing. Restart after system PATH changes.
4. **Connect / Test** runs a short prompt for CLI and text model connections. Sign-in, indexing and ordinary provider fees may apply. For plain CLI output the final nonblank line must be exactly `OK`. A trailing progress message or an approval prompt can prevent connection. MCP discovers tools without invoking them. Copilot, Jules and Suparagent check read access. A webhook must accept a test task and return `OK`.

### Managed Codex on Windows x64

**Connect → Coding agents → Codex → Connect** shows the pinned publisher, version, archive size, source, SHA-256 and destination. The [OpenAI 0.178.0 release](https://github.com/openai/codex/releases/tag/rust-v0.178.0) Windows x64 ZIP should be 204,292,953 bytes with SHA-256 `643ded08193b3212796d5674532ddc4d0b0ea070c7a1148f694ab60acb3ff675`. Orchestrator validates the complete extracted file tree and the CLI version before activating the installation under `tools/codex` in the data folder. The managed copy takes precedence over PATH. No system installer or PATH modification is required for Codex. The isolated edit test requires [Git for Windows](https://git-scm.com/download/win).

With confirmation, the CLI can open the official browser login. Existing API authentication is preserved and the test requires ChatGPT login. Verification uses your account to request one file in a disposable Git repository. It passes only if the process exits successfully, `hello.txt` contains exactly the 18 ASCII bytes `Hello Orchestrator` and no other files appear outside `.git`. Provider usage limits apply. **Verify** repeats this check. **Repair** reinstalls the pinned package, **Reinstall pinned version** downloads the same approved build without checking for a newer release and **Uninstall** removes the managed copy. Modified installations are kept beside the tools directory for manual review. Sign-in state belongs to the CLI. The other package-manager install actions remain separate and may change PATH or require elevated access.

**T3 Code** needs a running server configured for local execution. Before a connection check or a new task, you must approve `t3 project add {cwd}`. It registers the new test folder or project worktree in T3. Only successful registration starts the thread. The entry remains in T3 until you manage it there. Stop ends the waiting CLI. Check the server before discarding a worktree. A changed custom command does not inherit the registration step.

### Bot connections

- **Grok Bot** accepts a [routine webhook](https://docs.grok.com/grok-bot/routine-triggers). Use a trusted HTTPS routine URL and the separate bearer key. Tests send real events. The **submitted** status records an HTTP 200 receipt. Check Bot chat to see whether the routine ran.
- **ChatGPT Dots** requires a self-hosted bridge and a subscribed dot. See [MCP Events](https://developers.openai.com/plugins/build/mcp-events). Enter the HTTPS bridge URL ending in `/ask` and a bearer key. Testing checks for an active subscription. A task waits for a text reply from the bridge. Disconnecting does not revoke an event.
- **Claude Duet** and **Muse** are displayed as unsupported. [Duet help](https://support.claude.com/en/articles/17631495-get-started-with-claude-duet) describes app interaction and [Muse Network](https://about.fb.com/news/2026/12/muse-network-connect-your-muses-and-get-more-done-together/) describes user-authorized assistant connections. We found no documented public request and reply interface suitable for direct personal assistant control. Claude Code and Muse Code are separate products.

### Trust and verification

CLI prompts and file paths may be visible to other processes via command-line arguments. Keep sensitive content out of the prompt. The app restricts built-in templates, installer commands and probes. Supported custom environment overrides are `CI`, `NO_COLOR`, `FORCE_COLOR`, `LANG`, `LC_ALL`, `TZ` and `TERM`. The editor keeps hidden values unchanged unless you choose replacement.

User profiles always receive **untested** verification metadata. **Fixture-tested** means only an offline test with a local peer. Goal editing requires live edit evidence for the approved adapter. The Claude Code **Verify edit** action runs an exact-file test and binds its result to that CLI path, version and command.

Only connected profiles participate in `@all`. Use an exact ID to disambiguate names and aliases. Examples include `@codex review the changes`, `ask claude review this`, `tell T3 Code to explain this`, and `@deepseek explain the diff` after configuring a DeepSeek model. The default limit is one active run in total and one per agent. A prompt, attached path or repository may identify private information. Worktrees isolate files, but cannot restrict the provider's own network and login privileges.

## Add or change a profile without rebuilding

Open the **data folder** shown in Settings. Create a subfolder named `adapters` there. By default this is `%LOCALAPPDATA%\org.orchestrator.desktop\adapters`. Each UTF-8 JSON file must be at most 64 KiB and match the [schema](../engine/adapter.schema.json). Only use manifests from trusted sources. A rescan can execute the configured program's version check. Program execution is not sandboxed by a manifest.

For an example, copy [the Antigravity profile](../adapters/agy.json), change the ID, name and aliases to unused values, and save it under the new ID. Keep `install` and `login` empty and omit `register` in personal files. Use an empty version array or exactly `["program", "--version"]`. Choose **Rescan PATH** after current runs finish. Invalid or conflicting files appear as errors in the list. A changed command or endpoint requires a new test. A config export excludes manifest files, environment values and credentials. Back up personal manifest files separately without secrets.

- CLI and custom templates require exactly one separate `{prompt}` argument. `{cwd}` and `{model}` are optional separate arguments. Provide a fixed `model` property for the latter. Quote paths containing spaces. No shell operators, permission bypasses or embedded keys. On Windows use a native executable, supported npm wrapper or an explicit interpreter for a script. Use **Custom agent** for a one-off template.
- Plain output uses `terminal-tail`. A named final summary is preferred. Otherwise the report labels the terminal excerpt. For line-delimited JSON select `stream: jsonl`, `extract: json-field` and `field: answer.text` for a nested string. A missing final field fails the run. The Codex profile uses its documented final-message file.
- [MCP and ACP](protocols.md) use stdio JSON-RPC. Specify the startup command without a prompt. Tasks are sent through the protocol. The optional MCP server is disabled by default and requires a separate per-session allowlist.
- For a service profile, set `kind` to `api`, `http` or `mcp`, add `endpoint`, and supply an empty command template, detect string and version array. Use `auth: api-key` for bearer credentials or `none` for loopback. The existing model editor stores the key in Windows Credential Manager. Edit the JSON to change the endpoint, then rescan and supply the key for that address. Never put a session cookie, password, bearer token or key into a file.

## Text providers

Under **API model** select a native provider and enter a model ID. For **OpenAI compatible** use the separate Endpoint URL and Model ID fields. Enter a base such as `https://api.groq.com/openai/v1`. The worker appends `/chat/completions`. Use **OpenAI compatible (local)** for a keyless server, for example `http://127.0.0.1:1234/v1`. Substitute a model served by your deployment. See [provider contracts](providers.md) for the native formats.

**Fetch models** requests a list from supported model providers. **Test connection** can send a real request before saving. After a successful test, **Save & connect** applies the result once to the same provider, model and credential for up to five minutes. Re-enter the key for unsaved checks. A saved profile can also use **Connect / Test** without exposing its stored key to the webview. The Windows Credential Manager blob limit permits 1,280 UTF-16 characters for printable ASCII credentials. Provider headers require a single token without whitespace. Credentials remain in the open dialog if the vault write fails.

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

Every submission requires a review of the target, including when selected by `@all`. For Copilot and Jules a **submitted** report records the provider receipt. It cannot certify remote edits, tests, cancellation or completion. Inspect the remote result at the provider. A local worktree does not isolate a remote agent's own repository. The desktop never auto-merges, pushes or discards local work. See [the matrix](agents.md) for links, authentication and version-specific limitations.
