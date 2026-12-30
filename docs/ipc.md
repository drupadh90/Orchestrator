# Desktop protocol v1

The main webview calls Tauri `invoke("rpc", {method, params, requestId})`. Rust accepts only the methods below and an object for params. It starts the adjacent engine.exe with an absolute data directory argument and Windows CREATE_NO_WINDOW. Input/output are UTF-8 JSON-RPC 2.0 objects terminated by LF. No socket, shell expansion, credentials on argv, batch arrays or stdout logging. The shell opens each session with hello, id 0. Unsupported versions fail closed.

```json
{"jsonrpc":"2.0","id":0,"method":"hello","params":{}}
{"jsonrpc":"2.0","id":0,"result":{"protocol":1}}
{"jsonrpc":"2.0","id":1,"method":"prepare","params":{}}
{"jsonrpc":"2.0","id":2,"method":"bootstrap","params":{"rescan":false}}
{"jsonrpc":"2.0","id":3,"error":{"code":-32000,"message":"Choose a limit from 1 to 16"}}
```

Numeric ids increase per shell session. Each response has exactly one of result or error. Rust resolves result or rejects with the error message. Notifications have method and object params with no id. The shell retires an idle worker only after an explicit worker.reap allowance and the idle timeout. Pending reviews retain the worker for five minutes. Active MCP sessions keep it running. A retry with the same request ID and payload joins the existing job or retrieves the recent result. The client receives rpc.waiting after four seconds. A disconnect rejects outstanding requests. The webview receives stats events with app and per-run private working sets in MiB, measured on activity.

| Method | Params | Returns |
| --- | --- | --- |
| hello (internal) | {} | protocol 1 |
| bootstrap | rescan? boolean | agents, projects, runs, reports, messages, brain, settings |
| prepare (internal) | {} | true when the worker is ready. The first bootstrap schedules detection in the background |
| settings.save | any of concurrency, perAgent (1–16), theme (dark or light), project (registered path), conductor (eligible ID or empty), brainTier, brainSetup, brainIdle, maxIterations, maxPaidRuns, maxGoalMinutes | effective settings |
| agent.save | id? for edit, name, template, env? as a string map, or type api with name, provider and model | agent with connected reset |
| agent.test | id, approvedRegistration matching the reviewed registration command when required | run for a short prompt, an access check, or MCP discovery |
| agent.plan | id | trusted package plan and one-use token. An action can also request a model list, test a model or confirm its preview |
| agent.install | id, token, confirmed true | approved install result or queued PTY installation |
| project.add | path | project including Git state and recent commit subjects |
| chat | prompt, project, refs array, optional agent, confirmInPlace, remoteToken, planToken, parallel | pick, propose, confirm, remote, plan, runs or summary |
| brain.manage | action (status, download, cancel, delete or unload), tier as applicable, confirmed true for downloads and deletion | model state |
| brain.forget | confirmed true, no active tasks | true after deleting the selected conversation |
| goal.control | id, action (pause, resume or stop) | run with goal state |
| settings.location | path to an empty directory or previous workspace | selected workspace settings |
| config.export | path to a new JSON file | null |
| config.import | path to a trusted JSON file, confirmed true | null |
| chat.cancel | session | whether a pending planner request was cancelled |
| voice.control | session, action (start, mute, unmute, speak, end), confirmed for start, text for speak | speech session acknowledgment |
| reports.page | filter (Tasks, Archive, Tests), query, offset | up to 40 matching finished runs and reports |
| run.log | id, optional window flag | text tail up to 2,000 lines and 512 KiB of input. Window mode includes offset, end and attempt |
| run.stop | id | null on accepted stop request |
| history | query, offset? | up to 40 runs with matching reports and more flag |
| reports.summary | optional project, agent and today boolean | plain text |
| report.diff | id | diff text, token, canMerge, canPush, canDiscard, canKeep |
| report.action | id, token, action (merge, push, discard, keep), confirmed true | outcome text |

A plan token is single-use. Approval must repeat the prompt, project and references before expiry. The engine checks agent bindings, settings, manifest revision and Git baseline again. A new proposal never carries merge, push, discard or credential authority. A submitted remote job may continue after local disconnection.

## Records

A run has string id, taskId, task, agent, project, cwd and branch. A connection check has test true and an empty project. Started and finished times are nullable Unix seconds. Status is queued, running, stopped, failed or succeeded. An error string carries failure detail. Runs competing for one task share taskId and have individual id values. Reports reuse the run id and include summary, tests, files, stat, duration in seconds and disposition. A timing or terminal error never counts as a passing test.

## Internal notifications

| Direction | Method | Object fields |
| --- | --- | --- |
| Worker to shell | brain.busy | active during inference, model residency and transfers |
| Worker to webview via shell | brain.progress, brain.state | transfer status or full model state |
| Worker to webview via shell | brain.token | incremental reply or clarification text |
| Worker to shell | busy | active boolean protects the session from idle timeout |
| Worker to shell | pty.start | id, absolute cwd, absolute new log, argv array starting with an absolute executable path, env map |
| Worker to shell | pty.stop | id |
| Shell to worker | pty.exit | id, code, error, stopped |
| Worker to shell | test.result | id, agent, status for diagnostics |
| Worker to shell | credential | request correlation id, agent, provider |
| Shell to worker | credential.reply | request and key, empty when unavailable. Never emitted to the UI |
| Worker to webview via shell | changed | state invalidation, coalesced in the webview |
| Shell to webview | output | id and text, up to 32 KiB of source per 75 ms window |

Worker notifications are never accepted as public webview methods. The shell logs terminal bytes to disk before throttling live events. The read-only viewer coalesces notifications, replaces its bounded disk snapshot and reloads on completion. The optional attempt ID prevents old exit events from completing a new iteration. The approval token binds a freshly requested diff to a later explicit action. The worker also checks current Git state at action time.

## Native-only commands

The frontend calls `store_key` with id, provider and key. Only `has_key` and `remove_key` are exposed for managing an existing entry by id and provider. No frontend command retrieves a stored key. The worker requests credentials on demand for a queued model call or conductor request. Keyless loopback providers skip key lookup. For configurable endpoints use the returned credentialId in place of id. It binds the vault account to the provider, agent and destination. A legacy provider suggestion carries agent and task. The user must submit a new addressed chat request to execute it.

`open_link` accepts an HTTPS URL, including the GitHub releases page. The dialog plugin handles local file and folder selection.
