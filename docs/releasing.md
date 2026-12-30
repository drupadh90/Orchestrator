# Windows releases

The [release workflow](../.github/workflows/release.yml) runs when a tag matching `v*` reaches GitHub. Publishing is automatic once both the Ubuntu Python checks and the Windows build and tests pass. Keep tag creation restricted to maintainers.

## Before tagging

Review [verification results](verification-0.4.0.md) and the [desktop checklist](testing.md#manual-release-checklist). Confirm that account-backed edits, required provider checks and hardware-dependent tests have been assessed. A control test with synthetic speech cannot demonstrate microphone access on a user's computer. Check the release status in the README, changelog and notes before tagging.

1. Update the version in `package.json` and `src-tauri/Cargo.toml`. Refresh both lockfiles and document the changes in `CHANGELOG.md`. For version `0.4.0`, the release tag must be exactly `v0.4.0`. Review the [release notes template](release-notes.md) and confirm the link targets still match the intended repository.
2. Use Windows x64 with Git, WebView2, the MSVC build tools and Windows SDK, stable Rust for `x86_64-pc-windows-msvc`, Node 24 and an activated Python 3.12 environment.
3. From the repository root, run the following commands. Packaging stages the Python sidecar and assets required by the native test build.

```powershell
npm ci
python -m pip install -r requirements-build.txt
python -m pytest -q
python scripts/agents.py --check
npm test
npm run package
cargo test --locked --manifest-path src-tauri/Cargo.toml
python scripts/checksums.py --check
$portable = Get-Item -LiteralPath release/Orchestrator-Portable.exe
python scripts/smoke.py $portable.FullName --idle
```

Close other running instances before the smoke check. It launches the portable executable, requires a fresh reply from the bundled engine through the webview, and checks that the process count drops after the idle interval. The CI check omits the idle wait. For a separate live test, use `python scripts/smoke.py $portable.FullName --agent codex` with a signed-in CLI. This sends the short connection prompt and may use provider credits. CI does not use a model account.

## Manual updates

The workflow publishes both Windows executables and SHA256SUMS.txt. Use the stable download links and verify the SHA256 before opening the installer. No update signing secrets are required.

## Publish

Review the commit and confirm that `origin` points to the intended public repository. Push the tag only when ready to publish.

```powershell
git status --short --branch
git remote get-url origin
git tag -a v0.4.0 -m "Orchestrator v0.4.0"
git push --atomic origin main refs/tags/v0.4.0
```

The Windows build job has read-only repository permissions. It checks out the tag, verifies versions, installs dependencies, runs tests and launches the packaged app. It checks for the [WebView2 Runtime](https://learn.microsoft.com/en-us/microsoft-edge/webview2/concepts/distribution) and installs Microsoft's verified bootstrapper on the runner only if necessary.

The separate publish job downloads the tested assets and uses [GitHub CLI](https://cli.github.com/manual/gh_release_create) with `--verify-tag` and `--notes-file`. A tag with a hyphenated suffix creates a prerelease. Check the **Actions** logs and the **Releases** page for both executables and their checksums. The workflow does not overwrite existing releases.
