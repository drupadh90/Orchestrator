# Run in a child scope so piping this file to Invoke-Expression leaves no settings behind.
& {
    $ErrorActionPreference = 'Stop'
    $ProgressPreference = 'SilentlyContinue'
    $base = 'https://github.com/drupadh90/Orchestrator/releases/latest/download'
    $name = 'Orchestrator-Setup.exe'
    $stage = Join-Path ([IO.Path]::GetTempPath()) ("Orchestrator-" + [guid]::NewGuid().ToString('N'))
    $null = New-Item -ItemType Directory -Path $stage
    $manifest = Join-Path $stage 'SHA256SUMS.txt'
    $installer = Join-Path $stage $name
    try {
        Invoke-WebRequest -UseBasicParsing -Uri "$base/SHA256SUMS.txt" -OutFile $manifest
        $entries = @(Get-Content -LiteralPath $manifest | Where-Object {
            $_ -cmatch '^[a-fA-F0-9]{64}  Orchestrator-Setup\.exe$'
        })
        if ($entries.Count -ne 1) {
            throw "Expected exactly one SHA256 entry for $name. Nothing was installed."
        }
        $expected = $entries[0].Substring(0, 64)
        Invoke-WebRequest -UseBasicParsing -Uri "$base/$name" -OutFile $installer
        # Retain the read handle through launch to prevent replacement after validation.
        $stream = [IO.File]::OpenRead($installer)
        try {
            $sha = [Security.Cryptography.SHA256]::Create()
            try {
                $actual = [BitConverter]::ToString($sha.ComputeHash($stream)).Replace('-', '')
            }
            finally { $sha.Dispose() }
            if (-not $stream.Length -or $actual -ne $expected) {
                throw "SHA256 mismatch for $name. Nothing was installed."
            }
            Write-Host "Verified $name (SHA256 $actual). Opening setup."
            $process = Start-Process -FilePath $installer -Wait -PassThru
            if ($process.ExitCode -ne 0) {
                throw "Setup exited with code $($process.ExitCode)."
            }
        }
        finally { $stream.Dispose() }
    }
    finally {
        Remove-Item -LiteralPath $installer, $manifest -Force -ErrorAction SilentlyContinue
        [IO.Directory]::Delete($stage)
    }
}
