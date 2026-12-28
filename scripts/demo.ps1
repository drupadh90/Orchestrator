# Optional maintainer tooling. No capture dependencies are shipped in Orchestrator.
[CmdletBinding()]
param(
    [string[]]$Agents = @('codex','claude'),
    [string]$Scratch = 'C:\OrchestratorDemo',
    [switch]$Preflight
)
$ErrorActionPreference = 'Stop'
if ($Agents.Count -ne 2 -or $Agents[0] -eq $Agents[1]) { throw 'Select two different coding CLIs.' }
$oldPath = $env:Path
Push-Location (Join-Path $PSScriptRoot '..')
try {
    if ($Preflight) {
        python scripts/demo.py --preflight --scratch $Scratch --agents @Agents
        if ($LASTEXITCODE) { throw 'Demo preflight failed.' }
        return
    }
    if (!(Test-Path -LiteralPath 'node_modules/.bin/vite.cmd')) {
        npm.cmd ci
        if ($LASTEXITCODE) { throw 'npm ci failed.' }
    }
    npm.cmd run build
    if ($LASTEXITCODE) { throw 'Build failed.' }
    $python = Join-Path $PWD 'build\demo-python\Scripts\python.exe'
    if (!(Test-Path -LiteralPath $python)) {
        python -m venv build/demo-python
        if ($LASTEXITCODE) { throw 'Use a Python 3.12 environment.' }
    }
    & $python -m pip install 'playwright>=1.50,<2' 'Pillow>=11,<15' 'pytest>=8,<10'
    if ($LASTEXITCODE) { throw 'Could not install capture tools into the isolated environment.' }
    $env:Path = "$(Split-Path $python);$env:Path"
    & $python scripts/demo.py --scratch $Scratch --agents @Agents
    if ($LASTEXITCODE) { throw 'Capture did not complete. Review the reason above.' }
}
finally {
    $env:Path = $oldPath
    Pop-Location
}
