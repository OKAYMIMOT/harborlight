param(
    [ValidateSet("watch", "fast", "ci")]
    [string]$Speed = "watch",
    [switch]$Headless,
    [int]$KeepOpen = 12
)

$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
$PythonExe = Join-Path $RepoRoot ".venv\Scripts\python.exe"
$ScriptPath = Join-Path $RepoRoot "qa\pantry_day_stress_test.py"

$ArgsList = @($ScriptPath, "--speed", $Speed, "--keep-open", $KeepOpen)
if ($Headless) {
    $ArgsList += "--headless"
}

Write-Host "Launching Harborlight 200-Person Full-Day Visual Stress Test..." -ForegroundColor Cyan
& $PythonExe @ArgsList
exit $LASTEXITCODE
