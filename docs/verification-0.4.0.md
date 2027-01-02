# Orchestrator 0.4.0 verification

The [verification branch](https://github.com/drupadh90/Orchestrator/tree/verify/v0.4.0) started at `78343e0`. [Application changes](https://github.com/drupadh90/Orchestrator/commit/0610e4bbf05c9c7fb8f9bbfb6d12a5b5c26bda15) include the Python worker, Rust shell, interface and the 70-profile adapter catalog. The [follow-up build](https://github.com/drupadh90/Orchestrator/commit/34ea30caec70f85b792f5420775f1a9318543462) adjusts speech startup and graphics quality. The [connection fix](https://github.com/drupadh90/Orchestrator/commit/b66002fbcebfa12a21778bc6292c98412c1e2baf) aligns saved and unsaved model probes. Its [desktop run](https://github.com/drupadh90/Orchestrator/actions/runs/52811459365) uses Windows Server 2025 and Ubuntu. The branch workflow has read-only repository permissions and cannot publish binaries.

## Earlier verification runs

| Check | Result | Scope |
| --- | --- | --- |
| [Linux Python](https://github.com/drupadh90/Orchestrator/actions/runs/52811459365/job/163474008895) | 529 passed, 2 skipped | Includes offline adapter fixtures, Git repositories and fault recovery. |
| [Windows desktop](https://github.com/drupadh90/Orchestrator/actions/runs/52811459365/job/163474009220) | 531 Python tests, 24 frontend tests, 15 Rust tests passed, 2 Rust tests ignored | Both executable hashes verified. Setup, installed startup, removal and 72 portable app clicks passed. |
| Local regression rerun | 80 passed | Exercised failed sign-ins followed by a fresh connection, changed executables, stale approvals, cancellation and duplicate completion. |
| Frontend | 24 passed | Includes label spacing, quality selection, RPC and command behavior. The production UI compiled with installed dependencies. |
| Native shell on Windows 11 | 15 passed, 2 ignored | The process test waited for the running grandchild to exit. The public version query and the disposable credential round trip were opt-in. |
| [Managed Codex](https://github.com/drupadh90/Orchestrator/actions/runs/52811459365/job/163474009343) | Download, validation and uninstall passed | The runner checked the OpenAI 0.178.0 archive hash, complete extracted tree and CLI version in a clean account. It stopped before login. |
| [Windows speech](https://github.com/drupadh90/Orchestrator/actions/runs/52811459285/job/163474008110) | Passed | System.Speech recognized the generated project-status question, synthesized a response to a null output, muted, resumed and terminated the speech child. |
| [Chat controls](https://github.com/drupadh90/Orchestrator/actions/runs/52811459285) | 124 clicks passed | The compiled client displayed the recognized question, delivered the engine’s actual answer to speech synthesis, muted, resumed and hung up. No run was dispatched. |
| [Routing trials](https://github.com/drupadh90/Orchestrator/actions/runs/52706462715) | All three transfers passed | Each Windows runner paused, resumed and verified its model and the CPU runtime. The three jobs used commit `1aaf7ab`. |
| [Live local provider](https://github.com/drupadh90/Orchestrator/actions/runs/52811459500/job/163474008655) | Connected and answered | Qwen3 4B passed discovery and the exact response check before and after saving. The task result reached both the report and the combined digest. |
| [Adapter catalog](agents.md) | 70 profiles | Two profiles have historical live editing evidence, 57 have fixture coverage and 11 are unsupported. A catalog entry does not establish a working account. |

### Interaction and desktop performance

The [first portable run](https://github.com/drupadh90/Orchestrator/actions/runs/52806972396/job/163458613847) used Windows UI Automation for 72 clicks because WebView2 did not expose a debugging endpoint. It recorded 1,739 ms from Rust entry to the first workspace response and a 75.9 MiB private working set after closing the building and retiring the worker. Its accessibility counter recorded just five frame updates over eight seconds. That build did not record the reduced-motion setting.

On [the portable run at `b66002f`](https://github.com/drupadh90/Orchestrator/actions/runs/52811459365/job/163474009220), automatic quality selected Low. Windows requested reduced motion, so the app rendered discrete view changes. An animated frame rate cannot be inferred. The app reported 80 MB with the building open. Private working sets were 66.3 MiB at startup and 58.9 MiB after idle. The process count fell from nine to seven. The first workspace response took 1,806 ms in the portable app and 1,934 ms in the installed app, measured from Rust entry. This excludes portable extraction. Silent installation to a fresh temporary directory, startup with the installed Python worker and removal of the executables passed on that runner.

A separate [headless Chromium trial](https://github.com/drupadh90/Orchestrator/actions/runs/52811459285/job/163474008110) recorded a 247-frame counter increase in about eight seconds during the Low walkthrough with motion enabled. The sampled counter updates about once per second, so the 30.8 FPS estimate has timing uncertainty around the 30 FPS target. This measures the test browser. The portable and headless click totals overlap. The WebView2 debugging port was unavailable, so the packaged UI Automation pass did not run the CDP-specific Inventory utility.

Cold initialization of System.Speech on a [second fresh runner](https://github.com/drupadh90/Orchestrator/actions/runs/52807859439) exceeded the original 20-second deadline. The current worker allows 60 seconds, accepts hang-up during initialization and ignores a timeout queued before a successful start. Both a direct speech check and the complete synthetic Chat call passed on the subsequent runner.

### Verification build hashes

These SHA-256 values identify only the temporary MSVC build of `b66002f` on the [Windows runner](https://github.com/drupadh90/Orchestrator/actions/runs/52811459365/job/163474009220). A release rebuild has its own checksum file.

| File | SHA-256 |
| --- | --- |
| Orchestrator-Setup.exe | `05ae9e1d539300ced6c785305731c9433f182537aa51b50d0022047317f691dc` |
| Orchestrator-Portable.exe | `68923ca838ee9a26d390f825dcf74fb2b71b305e6070ab6c9e56cf085875cf40` |

### Routing accuracy

| Tier | Development | Held out | Verified bytes including runtime |
| --- | ---: | ---: | ---: |
| Low | 30/33 | 9/17 | 424,500,471 |
| Balanced | 33/33 | 11/17 | 2,525,075,255 |
| Performance | 31/33 | 12/17 | 5,055,578,487 |

A correct result requires the expected action and exact agent IDs. The best held-out result missed five prompts. Use explicit agent names and review the plan. The [model notes](brain.md#04-routing-trials) include elapsed times, working sets, prompt limitations and a separate compatible-provider trial with local weights.

## Real worktree comparison

The [recording](demo.gif) shows the compiled interface with a real local workspace. The two commands inventory the same project differently. Each created only `INVENTORY.md` and passed the sample test in a separate worktree. The original checkout stayed clean. The harness supplied process supervision and the browser transport. See [the procedure](demo.md), [workspace](workspace.png), [interior](interior.png) and [comparison](compare.png).

## Regression coverage

| Area | What the checks exercise |
| --- | --- |
| Worker and workspace | [Recovery and persistence](../tests/test_resilience.py) cover callback exceptions, duplicate credential replies, timeouts, goal dispatch and re-arming, stale approval tokens, corrupt run records, database transactions, workspace selection and report limits. |
| Commands and isolation | [Command validation](../tests/test_connect.py), [adapter processes](../tests/test_adapter_fixtures.py) and [Git safety](../tests/test_git_safety.py) cover unsafe flags, stale executable identity, environment restrictions, product probes, registration checks, filters and hooks. |
| Planning and communication | [Goal handling](../tests/test_goals.py), [model downloads and inference](../tests/test_localbrain.py), [bot routes](../tests/test_bot_routes.py) and [protocol checks](../tests/test_protocol_clients.py) exercise retries, error reporting, receipts, ACP, MCP and cancellation. |
| Desktop and interface | [Native checks](native-tests.md) and the [browser harness](../scripts/headless.py) cover process supervision, read-only terminal output, navigation, connection dialogs, report filters, project drafts, attachment limits, team floors and voice controls. |

## Remaining acceptance work

- An earlier signed-in PATH Codex edit succeeded. A separate managed Codex edit exited 1 on the development PC. No live managed edit passed in this round. An authenticated clean-machine task still needs to create only `hello.txt` with exactly the 18 required bytes.
- The app-managed package currently covers Windows x64 Codex. Other agents use existing CLIs, reviewed external installation steps or provider credentials. No hosted planner accuracy, paid API access, real Grok Bot webhook or ChatGPT Dots bridge was verified. Claude Duet and Muse lack verified inbound routes. See [live results](live-results.md).
- Physical microphone permission, recording, audible playback, tray restoration and native file pickers still need an interactive desktop trial. A hosted Windows Server runner does not represent a fresh consumer Windows 10 or 11 install.
- Click counts include repeated controls and navigation. They cannot establish exhaustive coverage of account-dependent, destructive and hardware-dependent controls. See [native test scope](native-tests.md).
- Release updates use an explicit GitHub version check. Packages are unsigned. The verification builds and hashes are temporary runner outputs. The [release workflow](https://github.com/drupadh90/Orchestrator/actions/workflows/release.yml) builds both packages again from the tag and publishes their checksums.
