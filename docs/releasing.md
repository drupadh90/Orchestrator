# Windows releases

The [release workflow](../.github/workflows/release.yml) runs when a tag matching `v*` reaches GitHub. Publishing is automatic once both the Ubuntu Python checks and the Windows build and tests pass. Keep tag creation restricted to maintainers.

## Before tagging

1. Update the version in `package.json` and `src-tauri/Cargo.toml`. Refresh both lockfiles and document the changes in `CHANGELOG.md`. For version `0.2.0`, the release tag must be exactly `v0.2.0`. Review the [release notes template](release-notes.md) and confirm the link targets still match the intended repository.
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

## Optional signed updates

By default the workflow attaches `Orchestrator-Setup.exe`, `Orchestrator-Portable.exe` and `SHA256SUMS.txt`. Keep these filenames stable for the README and [installer script](../install.ps1). Each release regenerates checksums for the actual uploaded builds. Local builds can have different hashes. With no signing secrets configured, in-app updates are unavailable.

To enable updates, generate a password-protected signing key with the [Tauri signer](https://v2.tauri.app/plugin/updater/). Run the command below on a trusted workstation, choosing a private path outside the repository. Keep an encrypted backup. Losing the signing key requires existing users to install a new trusted build manually.

```powershell
$keyPath = Read-Host 'Full private key path outside the repository'
.\node_modules\.bin\tauri.cmd signer generate --write-keys $keyPath
```

Under **Settings → Secrets and variables → Actions**, create all three repository secrets. Partial configuration fails the build.

| Secret | Value |
| --- | --- |
| `ORCHESTRATOR_UPDATE_PUBKEY` | Contents of the generated public `.pub` file |
| `TAURI_SIGNING_PRIVATE_KEY` | Contents of the matching private key file |
| `TAURI_SIGNING_PRIVATE_KEY_PASSWORD` | Nonempty password used during generation |

The build embeds the public key and the repository's `releases/latest/download/latest.json` URL. The signing step receives the private key and password only after tests and the portable smoke check. It signs the final installer with `signer sign --app-version`, checks the version in the signature's trusted comment, then creates `latest.json` for `windows-x86_64`. The updater verifies the downloaded installer's signature and signed version before installation. The portable executable remains a separate manual download.

The repository's release assets must be publicly readable for the updater. Verify an upgrade from a previous signed build before announcing the channel. Tauri updater signatures are separate from Windows Authenticode signing. SmartScreen can still warn users.

## Publish

Review the commit and confirm that `origin` points to the intended public repository. Push the tag only when ready to publish.

```powershell
git status --short --branch
git remote get-url origin
git tag -a v0.2.0 -m "Orchestrator v0.2.0"
git push --atomic origin main refs/tags/v0.2.0
```

The Windows build job has read-only repository permissions. It checks out the tag, verifies versions, installs dependencies, runs tests and launches the packaged app. It checks for the [WebView2 Runtime](https://learn.microsoft.com/en-us/microsoft-edge/webview2/concepts/distribution) and installs Microsoft's verified bootstrapper on the runner only if necessary.

The separate publish job downloads the tested assets and uses [GitHub CLI](https://cli.github.com/manual/gh_release_create) with `--verify-tag` and `--notes-file`. A tag with a hyphenated suffix creates a prerelease. Check the **Actions** logs and the **Releases** page for both executables and their checksums, plus the installer signature and feed when signing is enabled. The workflow does not overwrite existing releases.
