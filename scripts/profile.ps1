# Launch-to-first-workspace measurement using a filesystem event, with no polling timer.
[CmdletBinding()]
param(
    [string] $Executable = 'release\Orchestrator-Portable.exe',
    [switch] $Idle
)
$ErrorActionPreference = 'Stop'
$config = Get-Content -LiteralPath (Join-Path $PSScriptRoot '..\src-tauri\tauri.conf.json') -Raw | ConvertFrom-Json
$profiles = Get-ChildItem -LiteralPath (Join-Path $PSScriptRoot '..\adapters') -Filter '*.json' |
    ForEach-Object { Get-Content -LiteralPath $_.FullName -Raw -Encoding UTF8 | ConvertFrom-Json }
$minimum = @($profiles | Where-Object { !$_.preset -and !$_.endpoint -and $_.status -ne 'unsupported' }).Count
if (!$minimum) { throw 'Missing built-in agent catalog' }
$folder = Join-Path $env:LOCALAPPDATA "$($config.identifier)\diagnostics"
$null = [IO.Directory]::CreateDirectory($folder)
$log = Join-Path $folder 'last.jsonl'
$exe = (Resolve-Path -LiteralPath $Executable).Path
$watcher = [IO.FileSystemWatcher]::new($folder, 'last.jsonl')
$watcher.NotifyFilter = [IO.NotifyFilters]::LastWrite
$watcher.EnableRaisingEvents = $true
try {
    $options = @('--diagnose')
    if ($Idle) { $options += '--measure-idle' }
    $clock = [Diagnostics.Stopwatch]::StartNew()
    $process = Start-Process -FilePath $exe -ArgumentList $options -WindowStyle Hidden -PassThru
    do {
        $change = $watcher.WaitForChanged([IO.WatcherChangeTypes]::Changed, 30000)
        if ($change.TimedOut) { throw 'Close other app instances and retry. No bootstrap event received.' }
        $elapsed = $clock.ElapsedMilliseconds
        $lines = Get-Content -LiteralPath $log
    } until ($lines -match '"event":"bootstrap"')
    $process.Refresh()
    $launcher = [math]::Round($process.WorkingSet64 / 1MB, 1)
    $measurements = [ordered]@{ file = (Split-Path -Leaf $exe); wallMs = $elapsed; launchedProcessWorkingSetMiB = $launcher }
    if ($Idle -and !$process.WaitForExit(55000)) {
        $process.Refresh()
        $measurements.launchedProcessWorkingSetAt55sMiB = [math]::Round($process.WorkingSet64 / 1MB, 1)
    }
    if (!$process.WaitForExit(55000) -or $process.ExitCode -ne 0) { throw 'Diagnostic launch failed' }
    foreach ($line in Get-Content -LiteralPath $log) {
        $record = $line | ConvertFrom-Json
        $measurements[$record.event] = $record.value
    }
    if (!$measurements.awake -or $measurements.bootstrap.agents -lt $minimum) { throw 'Missing workspace proof' }
    if ($Idle -and (!$measurements.idle -or $measurements.idle.processes -ge $measurements.awake.processes)) {
        throw 'Missing worker retirement proof'
    }
    $measurements | ConvertTo-Json -Depth 6
}
finally { $watcher.Dispose() }
