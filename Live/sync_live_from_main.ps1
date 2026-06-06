# Forwards to Scripts\safe_promote_to_live.ps1 (backup + VERSION gate + merge live).
# Run from paper repo after committing on main:
#   powershell -ExecutionPolicy Bypass -File Live\sync_live_from_main.ps1

$ErrorActionPreference = "Stop"
$PaperRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$Safe = Join-Path $PaperRoot "Scripts\safe_promote_to_live.ps1"
if (-not (Test-Path $Safe)) {
    Write-Error "Missing $Safe - see Live\SAFE_GIT_PROMOTE.md"
}
& $Safe @args
exit $LASTEXITCODE
