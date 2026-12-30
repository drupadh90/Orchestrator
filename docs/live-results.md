# Windows live results

## 0.4.0 verification branch

On a [fresh Windows Server runner](https://github.com/drupadh90/Orchestrator/actions/runs/52811459365/job/163474009343), the managed installer verified the official Codex 0.178.0 archive and unpacked file tree, checked its executable version, then removed the managed files. The runner stopped before login. The managed edit attempt on a development PC exited with code 1 without producing the required file. No verified managed edit is claimed. The signed-in external CLI result below applies to an earlier build and a different installation.

The [two local inventory commands](demo.md) each passed a connection check and a task in an isolated worktree. These are local tools. No paid API keys, hosted planners or live bot accounts were used for this comparison. See [the current test report](verification-0.4.0.md).

### Compatible local model

The [Windows provider trial](https://github.com/drupadh90/Orchestrator/actions/runs/52811459500/job/163474008655) at `b66002f` downloaded and verified Qwen3 4B and the CPU runtime on the hosted runner. It used a separate, keyless server bound to that runner's loopback interface. Model discovery, an unsaved test, profile confirmation and a fresh saved connection check all succeeded. Both probes required exactly `OK`. For task `bedd4e77b694`, the engine sent the model a question about the capital of France. The answer contained Paris, the individual report and combined summary both retained it, and the project stayed empty.

An [earlier trial](https://github.com/drupadh90/Orchestrator/actions/runs/52810662513/job/163471277577) showed that the model copied the period from the preview prompt and replied `OK.`. The saved-profile probe received `OK`. Both probes now use the same unpunctuated instruction. Extra punctuation, lowercase replies and trailing login messages still fail the test.

## Earlier external CLI and bot checks

Checked 2026-12-28. This round covered the Codex sandbox regression and three named bots. See [the adapter catalog](agents.md) for the other agents and their existing verification levels.

| Agent | Route | Live task | Result | Evidence | Fix applied |
| --- | --- | --- | --- | --- | --- |
| Codex | Signed-in `codex exec` in a disposable Git worktree | Write `Hello Orchestrator` to `hello.txt` without a newline | Pass · `tested-live` | CLI 0.178.0, report `c00919738dd0`, 25.61 s. Exactly 18 ASCII bytes and no other file changes. | Set the working directory explicitly and prefer the Windows MXC sandbox. |
| ChatGPT Dots | Optional self-hosted MCP Events bridge | Question pending an eligible dot, plugin, subscription and bridge key | Blocked · `fixture-tested` | No configured bridge or active subscription available. Signed challenge, subscription, event, tool reply and report exercised offline. | Added the bridge and authenticated HTTPS adapter. |
| Claude Duet | No documented inbound route found | No task sent | Unsupported · `unsupported` | Anthropic documents user interaction and tools Duet can invoke. No verified way to submit a question to Duet and retrieve its answer programmatically. | Kept the entry visible and prevented accidental routing to Claude Code. |
| Grok Bot | Routine webhook, submission only | Question pending a configured routine and key | Blocked · `fixture-tested` | No configured webhook available. Offline HTTP 200 produced a receipt. The webhook exposes no reply or remote Stop. | Added a reviewed POST, a separately stored bearer key and a receipt-only report. |

Discovery found no configured bot connections or named local bot executables on the test machine. No GUI logins were automated. No real bot question, reply, report or cancellation was verified. Codex cancellation was not rechecked during the sandbox trial.

The separate **Muse** assistant remains unsupported. The [public Muse description](https://about.fb.com/news/2026/12/muse-network-connect-your-muses-and-get-more-done-together/) documents connections between assistants. No verified inbound task and reply interface was available for this test. Muse Code has a separate CLI profile.

## Codex diagnosis and reproduction

Two earlier edit attempts reported read-only access despite `--sandbox workspace-write`. The user configuration had no explicit sandbox mode, approval policy, Windows sandbox selection or project trust entry. In a fresh worktree, a managed workspace sandbox probe exited 1 with “registered Core process has no package identity”. The same write succeeded with `-c windows.sandbox=mxc` and then with `-c features.prefer_mxc=true`. This isolates a Windows sandbox startup problem on this machine. The original refusals did not include enough diagnostics to identify their precise cause.

The final run used the engine queue and a direct CLI subprocess, outside the packaged terminal. `codex login status` reported ChatGPT authentication. The CLI banner showed the expected worktree root, workspace-write and on-request approvals. The report included a summary and the file diff. The original checkout stayed clean and no commit was made.

The adapter now uses this template. The engine adds `--output-last-message` with a per-run file to collect the final answer.

```text
codex exec --cd {cwd} --sandbox workspace-write -c features.prefer_mxc=true {prompt}
```

This preference allows the managed fallback and leaves the user's persistent approval and trust settings alone. See [Windows sandbox options](https://developers.openai.com/codex/windows), [non-interactive execution](https://developers.openai.com/codex/noninteractive) and the [configuration reference](https://developers.openai.com/codex/config-reference).

To repeat the check, sign in through Codex, reset any saved custom Codex template to the current default, choose **Agents → Rescan PATH → Connect / Test**, then select a disposable project. Send `@codex Create only hello.txt containing exactly Hello Orchestrator with no newline. Do not commit.` Check the report and compare the bytes in the run's working directory.

## ChatGPT Dots setup

OpenAI describes [dots](https://help.openai.com/en/articles/20001530-getting-started-with-your-dot) and [MCP Events](https://developers.openai.com/plugins/build/mcp-events). The [optional bridge](../scripts/dot_bridge.py) uses a subscribed event to deliver a question and a tool call to receive the answer. Orchestrator never starts a public server. The following deployment is an unverified setup example for an administrator with an eligible account and a private host.

1. Use one service instance per owner and one active subscription. In the service environment, set `DOT_STATE_FILE` to an absolute path in an existing private directory outside the web root and repository. Its JSON contains the subscription callback and signing secret. Protect the directory and backups.
2. Provision two independent random 32-byte hex secrets, `DOT_APP_KEY` and `DOT_PROXY_KEY`, through a secret manager. Keep credentials, callback URLs, request bodies and authorization headers out of logs and source control.
3. Install Gunicorn in a dedicated Python environment on the service host. From the source root run the following behind an HTTPS reverse proxy. One worker keeps pending replies in one process. Allow at least 160 seconds for a response and enforce request size and rate limits.

   ```sh
   gunicorn --bind 127.0.0.1:8787 --workers 1 --threads 10 --timeout 180 'scripts.dot_bridge:create_app()'
   ```

4. Require OAuth for the owner's ChatGPT plugin on `/mcp`. After verifying the authorized owner, the proxy must replace any client Authorization header with `Authorization: Bearer <DOT_PROXY_KEY>`. On `/ask` forward the desktop bearer unchanged. Prevent external access to the Gunicorn port. Allow outbound HTTPS callbacks to public addresses on port 443. The bridge validates the resolved destination and TLS hostname, rejects redirects and signs the verification challenge and events.
5. Connect the HTTPS `/mcp` endpoint as a Streamable HTTP plugin. Ask the dot to subscribe to `question.created` with empty arguments `{}` and to answer each `question` by calling `answer_question` with the original `question_id` and a text `answer`. Authorize the tool as required. Refresh the subscription before it expires, within 24 hours. Unsubscribe before changing the recipient.
6. In **Agents → API model**, choose **ChatGPT Dots · MCP bridge**. Supply the full HTTPS URL ending in `/ask` and save only `DOT_APP_KEY` in the key field for Windows Credential Manager. **Connect / Test** checks the subscription without sending a question. Review and approve `@chatgpt-dots What is two plus two?` in a disposable project. Verify the returned text in the report.

The bridge accepts up to four pending questions and waits up to 145 seconds per answer. Restarting it loses pending questions. Stop ends the desktop wait. An event already delivered may still run.

## Grok Bot setup

The [documented routine webhook](https://docs.grok.com/grok-bot/routine-triggers) accepts an event. [Grok Bot MCP](https://docs.grok.com/grok-bot/mcp) describes tools the bot can use.

1. Create a Grok Bot routine with a Webhook trigger. Expect JSON such as `{"task":"What is two plus two?","id":"run-id","test":false}`. Configure the routine to ignore test events and answer ordinary tasks in Bot chat.
2. In **Agents → API model**, choose **Grok Bot · submit only**. Enter the complete credential-free HTTPS POST URL. Put the raw routine webhook key in the separate key field without a `Bearer` prefix. An xAI model key belongs to a different service.
3. **Connect / Test sends a real event** with `test: true` after confirmation. This can start a routine and incur charges. Once connected, review and approve `@grok-bot What is two plus two?` in a disposable project.
4. Check the report for HTTP 200 and open Bot chat to verify the outcome. A filter may skip an accepted event. Stop disconnects locally and cannot recall a submission. The webhook offers no reply polling or cancellation interface.

## Claude Duet evidence

Anthropic's [getting-started guide](https://support.claude.com/en/articles/17631495-get-started-with-claude-duet) and [product overview](https://claude.com/resources/articles/claude-duet) describe [Duet on the web](https://claude.ai/duet), mobile interaction and tools that Duet can use. The review found no documented inbound CLI, API, MCP, ACP, webhook or local server for a personal Duet conversation. Claude Code and the Anthropic Messages API are separate products. No Duet credentials are requested. A future documented endpoint or executable could use the custom API or command path.

## Offline verification

From the repository root, run the focused checks with the development environment active.

```sh
python -m pytest -q tests/test_dot_bridge.py tests/test_bot_routes.py tests/test_agents.py tests/test_routing.py tests/test_remote.py tests/test_registry.py
```

The Windows run passed 170 checks. These include loopback HTTP tests for delayed replies and Stop during a stalled read. Each test observed a single POST. Queue and report fixtures use disposable repositories. None of these checks establishes a live bot connection.
