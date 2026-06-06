# Install Windows Terminal profiles: ST Paper, ST Live (isolated trader consoles).
#   powershell -ExecutionPolicy Bypass -File Scripts\install_trader_terminals.ps1

$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $PSScriptRoot
$Merger = Join-Path $PSScriptRoot "merge_wt_profiles.py"

if (-not (Test-Path $Merger)) {
    Write-Error "Missing: $Merger"
}

Push-Location $ProjectRoot
try {
    py $Merger
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
} finally {
    Pop-Location
}

Write-Host ""
Write-Host "Trader runs in its own window; use Cursor/IDE/browser separately."
