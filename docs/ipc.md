# Desktop protocol v1

The main webview calls Tauri `invoke("rpc", {method, params})`. Rust accepts only the methods below and an object for params. It starts the adjacent engine.exe with an absolute data directory argument and Windows CREATE_NO_WINDOW. Input/output are UTF-8 JSON-RPC 2.0 objects terminated by LF. No socket, shell expansion, credentials on argv, batch arrays or stdout logging. The shell opens each session with hello, id 0. Unsupported versions fail closed.

```json
{"jsonrpc":"2.0","id":0,"method":"hello","params":{}}
{"jsonrpc":"2.0","id":0,"result":{"protocol":1}}
{"jsonrpc":"2.0","id":1,"method":"prepare","params":{}}
{"jsonrpc":"2.0","id":2,"method":"bootstrap","params":{"rescan":false}}
{"jsonrpc":"2.0","id":3,"error":{"code":-32000,"message":"Choose a limit from 1 to 16"}}
```

Numeric ids increase per shell session. Each response has exactly one of result or error. Rust resolves result or rejects with the error message. Notifications have method and object params with no id. The shell retires the worker after 60 seconds without outstanding requests or busy work, unless it is serving an authorized MCP session. A disconnect rejects outstanding requests. The webview receives stats events with app and per-run private working sets in MiB, measured on activity.

| Method | Params | Returns |
| --- | --- | --- |
| hello (internal) | {} | protocol 1 |
| bootstrap | rescan? boolean | agents, projects, runs, reports, settings |
| prepare (internal) | {} | true when the worker is ready. The first bootstrap schedules detection in the background |
| settings.save | any of concurrency, perAgent (1–16), theme (dark or light), project (registered path), conductor (model id or empty string) | effective settings |
| agent.save | id? for edit, name, template, env? as a string map, or type api with name, provider and model | agent with connected reset |
| agent.test | id, approvedRegistration matching the reviewed registration command when required | run for a short prompt, an access check, or MCP discovery |
| agent.plan | id | trusted package command, executable, source URL and one-use token |
| agent.install | id, token, confirmed true | queued, stoppable PTY installation after native confirmation |
| project.add | path | project including Git state and recent commit subjects |
| chat | prompt, project, refs array, optional agent, confirmInPlace, remoteToken | pick, propose, confirm, remote, runs or summary result with text |
| settings.location | path to an empty directory or previous workspace | selected workspace settings |
| config.export | path to a new JSON file | null |
| config.import | path to a trusted JSON file, confirmed true | null |
| run.log | id | text tail up to 2,000 lines and 512 KiB of input |
| run.stop | id | null on accepted stop request |
| history | query, offset? | up to 40 runs with matching reports and more flag |
| reports.summary | optional project, agent and today boolean | plain text |
| report.diff | id | diff text, token, canMerge, canPush, canDiscard, canKeep |
| report.action | id, token, action (merge, push, discard, keep), confirmed true | outcome text |

## Records

A run has string id, taskId, task, agent, project, cwd and branch. A connection check has test true and an empty project. Started and finished times are nullable Unix seconds. Status is queued, running, stopped, failed or succeeded. An error string carries failure detail. Runs competing for one task share taskId and have individual id values. Reports reuse the run id and include summary, tests, files, stat, duration in seconds and disposition. A timing or terminal error never counts as a passing test.

## Internal notifications

| Direction | Method | Object fields |
| --- | --- | --- |
| Worker to shell | busy | active boolean protects the session from idle timeout |
| Worker to shell | pty.start | id, absolute cwd, absolute new log, argv array starting with an absolute executable path, env map |
| Worker to shell | pty.stop | id |
| Shell to worker | pty.exit | id, code, error, stopped |
| Worker to shell | test.result | id, agent, status for diagnostics |
| Worker to shell | credential | request correlation id, agent, provider |
| Shell to worker | credential.reply | request and key, empty when unavailable. Never emitted to the UI |
| Worker to webview via shell | changed | state invalidation, coalesced in the webview |
| Shell to webview | output | id and text, up to 32 KiB of source per 75 ms window |

Worker notifications are never accepted as public webview methods. The shell logs terminal bytes to disk before throttling live events. The viewer reloads the final tail from disk after a run ends. The approval token binds a freshly requested diff to a later explicit action. The worker also checks current Git state at action time.

## Native-only commands

The frontend calls `store_key` with id, provider and key. Only `has_key` and `remove_key` are exposed for managing an existing entry by id and provider. No frontend command retrieves a stored key. The worker requests credentials on demand for a queued model call or conductor request. Keyless loopback providers skip key lookup. For configurable endpoints use the returned credentialId in place of id. It binds the vault account to the provider, agent and destination. An ambiguous Smart Mode suggestion carries agent and task. The user must submit a new addressed chat request to execute it.

`open_link` accepts an HTTPS URL. Tauri's dialog plugin selects local files or folders. `check_update` accepts no arguments and returns a newer version or null on a configured channel. `install_update` accepts no arguments and uses the version, URL and signature pinned by that check. A missing channel or signature produces an error.
