# Orchestrator 0.3.0 · Local Windows verification

28–29 December 2026 · Baseline `0524ebb` (v0.2.0). This report describes the local build tested at the time. The code later reached GitHub at `78343e0` without a release. See [0.4.0 verification](verification-0.4.0.md) for subsequent changes.

## Fixes and remaining limits

| Item | Result | Evidence |
| --- | --- | --- |
| Codex sandbox | Passed | The signed-in CLI created the requested file with workspace-write and on-request approval. The original checkout stayed clean. |
| Real comparison | Script provided | [One command](demo.md) prepares a disposable repo and requires two real editors. The seed and preflight were tested. Claude Code was absent from PATH, so there is no recording or comparison image. |
| Discovery | Measured below | Startup checks PATH without launching CLIs. Rescan PATH runs one version or login probe at a time with a 200 ms gap after each installed profile. The external tool itself can still use considerable RAM during a manual scan. |
| Automatic updates | Removed | Removed the unconfigured updater plugin, configuration and native updater. Settings links to GitHub releases for manual updates. Check the published hash before installing. |
| Setup and removal | Passed | Tested the published 0.2.0 and final local 0.3.0 installers separately. Interactive SmartScreen behavior remains unverified. |
| Six API presets | Loopback passed | Groq, Mistral, Together, LM Studio, vLLM and llama.cpp returned scripted HTTP replies. Tests verified URL path, request fields, authorization handling and response parsing. No live deployment was tested. |
| Remote Stop | Local disconnect | The UI separates a pending Dots answer from submission-only Grok Bot, Copilot and Jules tasks. Disconnect cannot recall remote work. The stalled-read and delayed-response tests each observed one POST. |

## Live trials

| Agent | Route | Live task and outcome | Evidence or blocker | Change |
| --- | --- | --- | --- | --- |
| Codex | CLI in isolated worktree | Passed exact file creation | Version 0.178.0, report `c00919738dd0`, 25.61 s. Only `hello.txt` changed, with exactly 18 ASCII bytes, `Hello Orchestrator`. | Explicit working directory and preferred Windows MXC sandbox |
| ChatGPT Dots | Optional MCP Events bridge | No live question or reply | No authorized bridge and active subscription configured | Added a bridge, subscription check and tool reply path |
| Claude Duet | No verified inbound interface | Unsupported | No documented task and reply path found | Added an explicit unsupported entry and prevented accidental routing to Claude Code |
| Grok Bot | Routine webhook | No live submission | No routine URL and key configured. The interface offers a receipt only. | Added a reviewed POST with separately stored key and a receipt report |

See [official references, setup and detailed results](live-results.md). None of the three named bots produced a live reply, summary or cancellation in these trials. Codex cancellation was not rechecked. The owner's narrower live-testing scope excluded other coding CLIs this round. [The 69 entries](agents.md) include 2 tested-live (Codex and the previous Antigravity result), 57 tested-fake and 10 unsupported.

## Brain and coding goals

| Option | Download and license | Memory | Action and exact target score |
| --- | --- | --- | --- |
| Rules | None | No model | 15/15 explicit routes on a separate probe |
| Qwen3 0.6B Q4_K_M | 396,705,472 bytes, Apache-2.0 | 772.3 MiB resident after the first answer in the five-request harness, 890.7 MiB in a separate frozen-worker smoke check | 15/33 (45.5%) |
| Qwen3 4B Q4_K_M | 2,497,280,256 bytes, Apache-2.0 | Estimated 2.7–3.3 GB | Unmeasured |
| Qwen3 8B Q4_K_M | 5,027,783,488 bytes, Apache-2.0 | Estimated 5.4–6.2 GB | Unmeasured |
| Provider | Existing account | Unmeasured | No live planner evaluation |

The [model guide](brain.md) records URLs, quantizations, context sizes and methodology. The CPU runtime is a separate 27,794,999-byte download. Switching from Low-end to rules terminated the model process. The development set was used for tuning. Canned replies scored 33/33, which tests validation and scoring only. No model ships in either package.

[Goal tests](../tests/test_goals.py) used scripted workers and disposable Git repositories. They cover a first-attempt pass, two corrections before a pass, repeated failure, effort selection, budgets and deadlines, pause and stop, verification failure, approval requests, parallel limits and one-shot chat. Verification uses fixed checks shown to the user. No paid multi-agent loop was live-tested. The retry policy changes effort when a reviewed option is available and keeps the approved worker. It cannot automatically substitute a different worker or model.

## Automated checks

| Check | Requested baseline | This build |
| --- | --- | --- |
| Python | 331 passed, 6 skipped | 444 passed, 0 failed, 0 skipped on Windows in 146.01 s |
| Vitest | 19 passed | 21 passed in four files |
| Explicit routing | 15/15 | 15/15, plus ID and alias tests in the Python suite |
| Rust | v0.2.0 had 9 standard tests and 1 opt-in | Cargo check and formatting passed. 7 standard tests passed after removing two updater tests. The separate Windows credential round-trip passed using a disposable entry. |
| Production build | Windows x64 | TypeScript, Vite, PyInstaller, Tauri NSIS, portable and checksum checks passed |

The [historical v0.2.0 report](verification-0.2.0.md) also recorded a separate Windows result of 337 passes. The new suite has not run on Linux or GitHub Actions. This build used Windows 11 Home Single Language build 26300, Ryzen 5 5600H, 5.86 GiB usable RAM, Python 3.12.16, Node 26.13.0 and Rust 1.100.1 with MinGW-w64. The GNU linker warned about merging multiple non-default Windows manifests. Both binaries launched.

## Local artifacts

| File | Bytes | SHA256 |
| --- | ---: | --- |
| `Orchestrator-Setup.exe` | 9,865,648 | `afba486cf85c8b31cf0f2f2cda13e0fb4e11d2b0cf3d3a4cc7da5f7611e3c012` |
| `Orchestrator-Portable.exe` | 12,635,287 | `36664fea958a333969774b290eaa1f887fceef0a4a7b34fa09f03e27e23a73e3` |

## Installation record

Both the published 0.2.0 setup and the final checksum-verified 0.3.0 installer were tested under the current Windows account with no existing Orchestrator installation. Each used a fresh destination and silent setup. The 0.3.0 setup exited 0, registered the correct version and location, and the installed app reached the real WebView and Python worker with 36 command records. The uninstaller exited 0. The executable, uninstaller, installation directory and registration were all gone.

No SmartScreen prompt was observed. These files had no Zone.Identifier stream. The test did not cover a clean user account or an interactive download with a browser's internet-origin marker.

## Desktop measurements

An earlier build of this upgrade used 128.5 MiB awake and 110.5 MiB after Python retired. The final build requests [WebView2's low-memory target](https://learn.microsoft.com/en-us/microsoft-edge/webview2/reference/win32/icorewebview2_19?view=webview2-1.0.4314.35) after launch without interaction, on loss of focus and after 15 seconds without input. Keyboard, pointer, wheel or focus events request normal operation. This is a best-effort browser setting. Background work and notifications continue. Older runtimes can ignore it.

| Executable | Wall ms | Rust to worker ready ms | Rust to workspace ms | Awake private MiB | Idle private MiB |
| --- | ---: | ---: | ---: | ---: | ---: |
| Portable, first final launch | 2,247 | 946 | 1,006 | 111.5 | 18.5 |
| Portable, repeat | 1,497 | 718 | 886 | 110.6 | — |
| Installed, first diagnostic launch | 2,636 | 1,696 | 2,327 | 65.6 | — |
| Unpacked, first incomplete trace | — | 1,978 | 2,011 | 108.3 | Unconfirmed |
| Unpacked, second incomplete trace | — | 1,033 | 2,170 | 108.8 | Unconfirmed |
| Unpacked, independent smoke test | — | 923 | 1,692 | 93.7 | 2.4, shell only |

Two PowerShell launches of the unpacked executable exited without a retirement record. The cause is unresolved. The independent Python smoke test passed in 61.859 seconds including its hold. It measured 0.06% of one core in the quiet interval. Only one process remained at idle, so the 2.4 MiB reading cannot represent an open WebView. Use the seven-process portable result for comparison.

**Startup.** The first portable launch missed the two-second goal by 247 ms. Of 2,247 ms, 1,006 ms elapsed from Rust entry to the reply. The other 1,241 ms includes process startup, temporary extraction, Windows loading and notification overhead. Worker startup overlapped WebView initialization. The PATH scan took 437 ms in the background. The cached repeat was under two seconds.

**Memory.** The original 0.2.0 first-launch measurement was 283.3 MiB awake and 38.1 MiB idle. A checksum-verified rerun of 0.2.0 during this build measured 144.1 and 65.4 MiB respectively, with other applications and compilation active. The final portable app stayed below 120 MiB at both awake samples and below the old idle target. Its process count fell from nine to seven. The wrapper's separate working set including shared pages was 15.5 MiB at launch and 14.3 MiB at 55 seconds. The diagnostic CPU sample measured 7.128% of one core during the quiet interval on the first portable launch. This was higher than the historical 0.752%. CPU and working sets vary with desktop load.

**Method.** The clock started before launching the process and stopped at the file notification for a real WebView workspace reply. No reboot or disk cache flush was performed. All launches returned 36 built-in command records. The clock does not measure the last pixel painted. The app records private working sets of its process tree three seconds after the first reply and after the 60-second worker timeout. These are samples, not peak allocations. No agent or model ran during the final desktop profiles.

**Engine.** A separate fresh workspace with the frozen worker measured 25.73 MiB total and 13.75 MiB private working set immediately after prepare. Three seconds after bootstrap it used 26.02 MiB total and 13.82 MiB private. Both exceed the requested ~11 MB RSS. Deferring HTTP imports reduced private memory from 15.93 MiB in an earlier pass. The worker confirmed missing-model fallback, local status, conversation clearing and zero agent runs.

## Reproduce

Follow [Windows environment setup](testing.md). Close running instances before the desktop probes.

```powershell
python -m pytest -q
python scripts/agents.py --check
python scripts/probe_routing.py
python scripts/brain_eval.py
npm.cmd test
npm.cmd run package
cargo check --locked --manifest-path src-tauri/Cargo.toml
cargo test --locked --manifest-path src-tauri/Cargo.toml
cargo test --locked --manifest-path src-tauri/Cargo.toml windows_keychain_roundtrip -- --ignored
python scripts/checksums.py --check
python scripts/probe_engine.py
.\scripts\profile.ps1 -Idle
.\scripts\profile.ps1
.\scripts\profile.ps1 -Executable src-tauri/target/release/orchestrator.exe -Idle
python scripts/smoke.py src-tauri/target/release/orchestrator.exe --idle
```
