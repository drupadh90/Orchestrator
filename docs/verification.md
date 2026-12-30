# Historical Windows verification for v0.1.0

These numbers describe earlier artifacts. See [the v0.4.0 report](verification-0.4.0.md) for the current verification branch.

The local x64 build used Python 3.12.16, Node.js 26.13, Rust 1.100 with the GNU toolchain, MinGW-w64 and WebView2. The [release workflow](../.github/workflows/release.yml) targets MSVC. These measurements cover development builds before the final project rename. Published binaries may have different sizes and performance. See the [release run](https://github.com/drupadh90/Orchestrator/actions/workflows/release.yml) for the tagged build.

## Orchestrator release check

The renamed local setup (10,377,053 bytes) opened and responded. It was closed before installation. The portable build (13,330,804 bytes) returned seven agent records and passed the 60-second idle check. The application tree dropped from 107.7 MiB to 32.7 MiB. Startup from Rust entry took 2.135 seconds, above the two-second target even before extraction. The idle sample used 0.564% of one core. These are local GNU build measurements. The GitHub binaries use MSVC.

The 190 Python and 19 frontend tests passed. The Rust suite initially reported a child still present in a process snapshot immediately after Stop. All nine standard Rust tests passed on five consecutive reruns. A follow-up test change on main waits up to three seconds for the specific child process handle to signal exit. Five more Rust suite runs passed. This change affects test code only.

## Phase measurements before the rename

The desktop diagnostic opens the webview and requests the workspace through Rust and the frozen Python worker. **Startup** measures Rust entry to the first workspace response. **Awake** covers the app's private working set, including WebView2 and the worker. It excludes external agents and the temporary parent launcher. Each row is a sample on one Windows machine, with varying cache and build load.

| Phase | Startup | Awake | Verification |
| --- | ---: | ---: | --- |
| 1 · Shell | 2.466 s | 111.2 MiB | Development launch and worker handshake. The standalone debug build took 2.141 s and used 102.6 MiB awake and 24.8 MiB idle. |
| 2 · CLI supervision | 1.661 s | 114.0 MiB | Live Codex connection, fake CLI adapters and PTY tests. A separate startup without a connection took 3.695 s and used 99.2 MiB. |
| 3 · Routing and queue | 2.125 s | 112.1 MiB | Routing, persistence, concurrency and temporary Git worktrees. 93 Python tests and 12 frontend tests passed. |
| 4 · Review | 1.488 s | 113.1 MiB | Report, comparison and review tests, including temporary Git repositories. 143 Python and 15 frontend tests passed before five more review checks. |
| 5 · API models | 2.224 s | 113.9 MiB | Simulated provider responses and real Windows credential round trip. 179 Python and 17 frontend tests passed. |
| 6 · Agent coverage | 1.188 s | 114.9 MiB | 190 Python and 19 frontend tests passed. A separate Antigravity connection used 119.3 MiB for the app. |
| 7 · Release | 0.788 s | 109.7 MiB | Final portable build with 50.0 MiB idle and 0.124% of one CPU core over the idle sample. |

## Phase 7 results

- **218 automated tests passed** across 190 pytest, 19 Vitest and 9 Rust tests. An additional opt-in Rust test created, retrieved and removed a disposable Windows Credential Manager entry successfully.
- **Windows packages** include the 10,376,038-byte NSIS setup and the 13,331,881-byte portable executable. The installer launched and responded. It was closed before installation. The bundled portable app launched without the build toolchain on PATH and Codex CLI 0.178.0 returned exactly `OK`.
- **Performance** met the idle RAM target on this computer. A repeat launch took 1.381 s including extraction. Consistent sub-two-second cold startup remains unverified.

## How to interpret the results

The portable idle check ran for 61.875 s. The app process tree dropped from nine processes to seven after the worker timeout. The separate NSIS launcher measured 14.5 MiB of total working set during that run. This includes shared pages, so it is a different measurement from the app's private figure. With Codex active the app measured 114.2 MiB and the CLI tree measured another 179.2 MiB.

A filesystem watcher measured elapsed time from external process launch to the first recorded workspace reply. The direct release executable took 2.757 s, 1.632 s and 0.723 s in separate runs. Switching the portable wrapper from solid LZMA to zlib increased the file size by about 3 MB, with observed launch times of 2.686 s before the change and 1.702 s and 1.381 s after it. The installer retains LZMA compression. These trials used the existing Windows session with no cache flush. They do not establish fresh-install startup performance.

## Coverage and remaining checks

- Codex CLI 0.178.0 returned exactly `OK` in development and in the final portable build. Antigravity CLI 1.5.31 did so in development. These were connection tests. No real agent was asked to modify a user repository.
- Claude Code, Gemini CLI, OpenCode, Aider and Grok Build were unavailable for live checks. Custom agents used local test scripts. OpenAI, Anthropic, xAI, Gemini, OpenRouter and Ollama used simulated HTTP responses. No live model-provider endpoint or live Smart Mode conductor was tested.
- Tests exercised routing, queue recovery, worktree isolation, reports, merge, discard and push against disposable local Git repositories. No remote service received a push. Manual UI checks covered agent detection, the command palette, chat navigation, settings and an empty report summary. The complete onboarding time, full manual comparison flow and clean-account installation remain unverified.
- The local GNU linker warned about multiple non-default manifests during resource merging. The executable and both launch checks succeeded. Check icon, DPI and manifest behavior on the first MSVC build.
- Both local executables are unsigned. Live signed updates require a configured feed and signing keys. The workflow was checked locally for YAML syntax and PowerShell parsing. The signed upgrade path remains untested.

See the [test commands and manual checklist](testing.md), [agent references](agents.md) and [release guide](releasing.md).
