# Connect tools and agent harnesses

Use **Agents** to connect a local ACP agent, a specific MCP tool, or a remote MCP endpoint. Local processes run in the task's working directory. A Git task uses the same isolated worktree and review flow as other CLI runs. A remote endpoint receives data over HTTP and has no direct access to the local worktree. The external service may have its own permissions and side effects.

## MCP client

For a Streamable HTTP server, choose **API model → MCP over HTTP**. Give the connection a unique name. In the existing endpoint field enter the full MCP endpoint and tool name separated by a vertical bar, for example `https://tools.example.org/mcp | review`. Enter a bearer key in the password field. Keys stay in Windows Credential Manager. The **local** choice accepts a loopback endpoint without a key. HTTP without TLS is restricted to loopback. The client does not perform OAuth login or follow redirects. It accepts a JSON reply or a result delivered over an SSE response to its POST.

For stdio, copy a JSON manifest into the `adapters` subfolder of the active data directory. The example below is an illustration, with a fictional local executable and tool. Replace the command, arguments, links and date with those for your trusted server. Save the file as `review-tool.json` and choose **Rescan PATH**.

```json
{
  "id": "review-tool",
  "name": "Review tool",
  "aliases": ["reviewer"],
  "kind": "mcp",
  "detect": "my-review-server",
  "version": [],
  "installUrl": "https://example.org/install",
  "install": [],
  "auth": "none",
  "template": "my-review-server",
  "stream": "jsonl",
  "extract": "protocol",
  "cancel": "protocol",
  "capabilities": ["chat", "reports"],
  "tool": "review",
  "arguments": {"request": "{prompt}", "directory": "{cwd}"},
  "source": "https://example.org/tools",
  "checked": "2026-12-27",
  "status": "untested",
  "notes": "Illustrative configuration. Replace with the official command for your tool."
}
```

For remote tools requiring a custom argument shape, replace the executable with `"detect": ""` and `"template": ""`, add `"endpoint": "https://tools.example.org/mcp"`, and set `auth` to `api-key` for bearer authentication. Edit the connection in Agents to supply the key. Omit the directory argument when the service does not need it. Sending `{cwd}` shares a local path.

**Connect / Test** discovers available tools and checks selection. It does not call the tool. A task invokes the selected tool once. Absent an explicit tool name on stdio, the client selects a tool only when exactly one exists. By default the tool gets `{"prompt":"{prompt}"}`. An `arguments` object can map the prompt and current directory into nested JSON values. Replacements happen once, without shell evaluation. Text content or a structured JSON result becomes the report.

The client defaults to MCP `2025-11-25`. It accepts initialization replies for that revision, `2025-06-18`, `2025-03-26` and `2024-11-05`. A stdio manifest may specify `"protocolVersion": "2026-07-28"` for per-request version metadata and `server/discover`. The HTTP route uses the initialization handshake. Interactive elicitation, tool approvals and multi-step input requests are unavailable. Stop requests cancellation on stdio and ends the local process tree. Stopping an HTTP request interrupts the local connection. Verify the remote tool's state independently before retrying.

## ACP client

Copy a bundled ACP adapter such as [Kimi](../adapters/kimi.json). Use a new ID and specify the documented stdio command in `template`. Keep `kind` set to `acp`. In a user manifest, leave `install` empty, omit `login`, and set `version` to an empty list or the documented executable with `--version`. Sign in using the CLI itself. Only install a manifest from a source you trust.

The client uses ACP version 1. Each run starts a fresh session with the selected worktree as `cwd`, sends one text prompt and records streamed assistant text. Tool status updates appear in the log. Only `end_turn` with assistant text counts as a successful result. The desktop advertises no extra filesystem or terminal capabilities to the peer. Permission requests are declined and the client continues to await a final turn from the peer. Stop sends `session/cancel` and closes the local process tree. Session resume is outside this one-turn adapter.

## Optional local MCP server for Windows

The desktop can also accept MCP tool calls from another **trusted** local harness. This mode is off by default. It requires the [stdio helper](../scripts/mcp_server.py), its matching source checkout and Python 3.12 for the harness. The installed desktop still uses its bundled Python. The helper uses an authenticated Windows named pipe and the existing worker's queue. It starts no extra desktop engine and opens no HTTP port. The desktop worker stays awake until you exit the app when this mode is active.

1. In Orchestrator select an existing local Git repository root, connect the built-in CLIs you intend to allow, then fully quit the app.
2. In a dedicated PowerShell 7.2+ session, set a unique session token, the exact registered project path and a comma-separated allowlist of built-in CLI IDs. Replace both local paths. Launch the desktop from that shell. Wait until the workspace has opened and agent detection has finished.

```powershell
$env:ORCHESTRATOR_MCP_TOKEN = [Convert]::ToHexString([Security.Cryptography.RandomNumberGenerator]::GetBytes(32))
$env:ORCHESTRATOR_MCP_PROJECT = (Resolve-Path 'C:\\Projects\\example').Path
$env:ORCHESTRATOR_MCP_AGENTS = 'codex,agy'
Start-Process -FilePath 'C:\\Apps\\Orchestrator-Portable.exe'
```

3. Configure your trusted harness to run the following command as a stdio MCP server. Replace the paths with the interpreter and script on your machine. Launch the harness from the same shell and ensure its helper inherits `ORCHESTRATOR_MCP_TOKEN`. Some harnesses use an environment allowlist. Never put the token into a command line, a project file or a chat.

```powershell
& 'C:\\Python312\\python.exe' -I 'C:\\Source\\Orchestrator\\scripts\\mcp_server.py'
```

4. Ask the harness to call `list-agents` first. To end the session quit the desktop and the harness, then close the dedicated shell. Use a fresh random token on restart. Any process inheriting the token can issue requests for the lifetime of the session. Avoid launching unrelated processes from the same shell.

| Tool | Arguments | Result |
| --- | --- | --- |
| `list-agents` | `{}` | Connected and detected built-in command-line agents in the allowlist, excluding custom overrides |
| `run-task` | `{"agent":"codex","task":"Review the current test suite"}` | One queued or started run with its own ID. Inspect its result separately. |
| `get-report` | `{"id":"<run id>"}` | Status and, once finished, the summary, diff statistics, test evidence and duration |

The allowlist authorizes real CLI runs, including any costs and permissions that the CLI carries. Review prompts before authorizing a harness. Git worktrees isolate edits but do not confine an external executable. The bridge accepts no custom commands, model endpoints, alternate projects, attachments, in-place runs, `@all` destinations or Git approval operations. Only IDs issued through the same desktop session are readable. A changed workspace or different selected project blocks further calls. At most 1,024 runs can be submitted per session. A lost connection does not undo an already submitted task. Check the desktop history before retrying. Stop runs and approve or discard changes in the desktop only.

## References and offline verification

The [MCP transport](https://modelcontextprotocol.io/specification/2025-11-25/basic/transports), [tool contract](https://modelcontextprotocol.io/specification/2025-11-25/server/tools), [per-request version negotiation](https://modelcontextprotocol.io/specification/2026-07-28/basic/lifecycle), [ACP initialization](https://agentclientprotocol.com/protocol/initialization) and [prompt turns](https://agentclientprotocol.com/protocol/prompt-turn) were checked on 2026-12-27. Python's [connection API](https://docs.python.org/3.12/library/multiprocessing.html#listeners-and-clients) provides the named-pipe authentication. Application data uses bounded JSON bytes.

Run these checks in a regular Windows session where local child processes can use the same Windows pipe namespace. The tests exercise local fixtures and the Python worker, with no live model requests.

```powershell
python -m pytest -q tests/test_protocol_clients.py tests/test_mcp_server.py tests/test_remote.py
```
