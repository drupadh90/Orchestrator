# Orchestrator v0.2.0 local verification

Measured on 27 December 2026. These results apply to the local x64 GNU build. The [release workflow](../.github/workflows/release.yml) builds with MSVC and generates its own checksums. No tag or public release was created during verification.

## Environment

Windows 11 Home Single Language, build 26300, AMD Ryzen 5 5600H with six cores and 5.86 GiB usable RAM. The build used WebView2, Git for Windows 2.56.0, Python 3.12.16, PyInstaller 6.22.3, Node 26.13.0, Rust 1.100.1 and MinGW-w64. No OS or disk cache was flushed. This was a working desktop, with other applications present.

## Automated checks

| Check | Baseline at `0b9b1da` | Local v0.2.0 result |
| --- | --- | --- |
| Python on Windows | 190 passed | 337 passed, 0 failed, 0 skipped |
| Python on Linux | 187 passed, 2 failed, 1 skipped, supplied externally | No Linux runtime was available. The tag workflow requires the Ubuntu test job to pass before publishing. |
| Vitest | 19 passed | 19 passed across four files |
| Production UI | 168 KB reported externally | TypeScript and Vite passed. Seven files total 157,236 bytes before compression. |
| Rust | 9 passed, 1 opt-in test ignored | Cargo check passed. 9 standard tests passed, 1 ignored by default. That opt-in credential test also passed separately. |
| Routing | 8/8 supplied externally | 390/390 command checks across 36 built-in command and stdio profiles, plus tests for configured model aliases, suggestions and broadcast |

The routing check combined each ID, printed name and alias with `@name hello`, `ask name hello` and `tell name to hello`. It checked both the selected ID and the exact remaining text. The [registry tests](../tests/test_registry.py) repeat these checks with a configured DeepSeek profile as well.

## Fixes and release checks

1. **Non-Git folders.** The engine accepts the stable Git error prefix and checks for a repository marker first. The alternate mount-point wording and a damaged marker are both covered on Windows. There was no WSL installation or Linux container runtime here.
2. **Downloads.** The [README](../README.md) uses direct stable filenames for setup and portable, with prerequisites under the main link. They require the first public release with these asset names.
3. **Installer.** Five offline release checks passed. The PowerShell pipeline downloaded from a localhost fixture, hashed the bytes and reached an intercepted launch only for the matching file. Mismatched, missing and duplicate checksum entries prevented launch. The asset checker also rejected an altered portable file and an empty installer.
4. **Release automation.** Both executable hashes were verified locally. The tag workflow requires Linux and Windows checks and uses the [release notes template](release-notes.md). GitHub Actions, remote downloads and signed updates remain unverified.
5. **README proof.** No real comparison image was available. The Demo section includes capture steps and placeholders for the PNG and GIF.
6. **Measurements.** Earlier results are retained in [historical verification](verification.md). Current results follow below.
7. **Startup.** The shell starts the frozen worker in parallel with WebView2. First bootstrap returns the catalog immediately, with an asynchronous scan and a 15-minute cache. A manual rescan invalidates the cache.

## Installed agents and other interfaces

See the [generated per-profile matrix](agents.md) for all 66 entries, official references, dates, capabilities and limitations. Only one is marked tested-live. Fifty are tested-fake, six untested, and nine unsupported. The catalog includes model presets, protocol families and unavailable tools. It is not a count of connected coding agents.

The live trials used the adapter arguments and Git isolation code in an empty disposable repository. Each CLI was asked to create only `hello.txt` containing the exact ASCII bytes `Hello Orchestrator` with no newline, then report. Original checkouts stayed clean. These were CLI trials, separate from the desktop startup check.

| Installed tool | Observed result |
| --- | --- |
| Antigravity 1.5.31 | Created the exact file and reported it. A later version probe showed 1.6.4, which was not retested for editing. |
| Codex 0.178.0 | Two attempts exited zero without creating the file. Its report cited read-only sandbox approval restrictions. No bypass flags were added. |
| Auggie 0.37.0 | Two attempts exited zero without creating the file. The cause was not established. The version probe also timed out during compilation and succeeded on retry. |
| T3 Code 0.1.16 | Checked installed project and thread command help. No running server for a live task. The fixture covers registration approval, a failed or stopped registration and the subsequent thread command. |

The packaged worker loaded the exact 66 source manifests. In a separate temporary workspace a valid personal profile appeared alongside an error for a malformed JSON file. All four installed tools returned versions. An extra run of the Windows pipe handshake with the frozen worker verified MCP discovery and rejection of an unauthorized task. The opt-in Rust test stored a disposable value in Windows Credential Manager, read it back and verified its removal.

Offline tests covered 29 CLI profiles, seven ACP profiles and a personal JSONL command, including streaming, failure and cancellation. Separate tests covered protocol clients, the optional local MCP server, credentials, model proposals, webhooks and remote confirmation. No paid model API request or real cloud task was submitted for these checks. No third-party package installer was run. Remote submission receipts cannot establish that a remote task finished.

## Windows packages and performance

| Local unsigned artifact | Bytes | SHA256 |
| --- | ---: | --- |
| `Orchestrator-Setup.exe` | 10,487,472 | `0434bc055a750cf5f52023eda4bc810fc4815ed9980cdd27ed86d84c9ac85b7e` |
| `Orchestrator-Portable.exe` | 13,446,687 | `a6d5d9586f5a9937a8f2d7dbd8e2a3ca9a777c7e8a6731285fc42aba7f9b39be` |

The GNU linker emitted a Windows resource warning about multiple non-default manifests. Both packages built and passed the checksum check. Setup opened, became responsive and was closed without installing. An installed desktop session and an uninstall were not tested.

### Time to the first workspace response

Every diagnostic session reached the real WebView, received 36 built-in records and used the bundled worker. The first portable run had no current discovery cache. Subsequent launches used the 15-minute cache. All times below are in milliseconds.

| Launch | Wall time | Spawn and handshake | Worker ready | WebView request | Workspace reply | Awake private MiB |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Portable, first launch of final build | 2,055 | 836 | 854 | 1,084 | 1,093 | 283.3 |
| Portable, repeat | 1,822 | 785 | 799 | 1,044 | 1,051 | 123.8 |
| Unpacked release executable, first launch of final build | 767 | 308 | 320 | 559 | 563 | 114.4 |
| Unpacked, repeat | 521 | 192 | 204 | 499 | 506 | 126.6 |
| Unpacked, idle check | 604 | 199 | 211 | 531 | 537 | 120.0 |

**Startup budget.** The earlier 2,135 ms measurement started at Rust entry. On the same clock, the final portable build reached the first workspace response in 1,093 ms. The first launch including the portable wrapper missed two seconds by 55 ms. The 962 ms outside the Rust clock includes process startup, temporary extraction, Windows loading and notification overhead. The background probe took 6,922 ms and finished after bootstrap. The unpacked executable avoids the portable wrapper.

**Timing method.** Wall time starts just before PowerShell launches the process and ends on the diagnostic file notification for the workspace response. It measures the first response to a webview request, not final pixel paint or a machine reboot. Worker ready, WebView request handling and workspace reply are elapsed times since Rust startup. The bridge can receive a webview request while the worker is starting and service it later. Those times overlap. Spawn and handshake is a duration. Two exploratory runs on an earlier build took 4,272 ms portable and 8,404 ms unpacked. Launch time varied substantially across the session. No universal cold-start guarantee is implied.

### Memory and worker retirement

**Idle budget met.** Three seconds after the first portable reply, the app tree used 283.3 MiB of private working set across 12 processes while version probes were still running. After worker retirement the seven remaining processes used 38.1 MiB. The portable wrapper is outside that tree. Its separate working set including shared pages was 14.5 MiB at bootstrap and 12.7 MiB 55 seconds later. Both samples leave ample headroom at idle under the 120 MB budget. Awake memory during discovery can exceed that budget substantially. The app reported 0.752% of one core in the 25-second quiet interval before worker retirement.

The cached unpacked run measured 120.0 MiB awake across nine processes, 40.2 MiB idle across seven, and 0.252% of one core over the quiet interval. All private-memory measurements used Windows private working sets. The separate CI-style portable smoke check also passed with 36 records and a 718 ms response from Rust entry.

## Reproduction

Run the [Windows setup steps](testing.md) first. Quit other instances of the desktop app before running the launch tests.

```powershell
python -m pytest -q
python scripts/agents.py --check
npm.cmd test
npm.cmd run package
cargo check --locked --manifest-path src-tauri/Cargo.toml
cargo test --locked --manifest-path src-tauri/Cargo.toml
# Optional test creates and removes a disposable credential
cargo test --locked --manifest-path src-tauri/Cargo.toml windows_keychain_roundtrip -- --ignored
python scripts/checksums.py --check
.\scripts\profile.ps1 -Idle
.\scripts\profile.ps1
.\scripts\profile.ps1 -Executable src-tauri/target/release/orchestrator.exe
.\scripts\profile.ps1 -Executable src-tauri/target/release/orchestrator.exe -Idle
python scripts/smoke.py release/Orchestrator-Portable.exe
```

For publication after approval, see [the release instructions](releasing.md#publish).
