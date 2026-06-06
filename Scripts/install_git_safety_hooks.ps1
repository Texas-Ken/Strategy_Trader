# One-time: install git safety (hook + skip-worktree on trader).
$ErrorActionPreference = "Stop"
$PaperRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$Trader = "Alpaca_Trader.py"
$HookSrc = Join-Path $PSScriptRoot "git-hooks\pre-checkout"
$HookDst = Join-Path $PaperRoot ".git\hooks\pre-checkout"

Set-Location $PaperRoot

if (-not (Test-Path $HookSrc)) { throw "Missing $HookSrc" }
$hooksDir = Split-Path $HookDst -Parent
if (-not (Test-Path $hooksDir)) { New-Item -ItemType Directory -Path $hooksDir -Force | Out-Null }
Copy-Item $HookSrc $HookDst -Force
git config core.hooksPath .git/hooks

# Strongest lock: git will not overwrite trader on checkout/merge unless forced.
git update-index --skip-worktree $Trader

Write-Host "OK: pre-checkout hook installed to .git/hooks" -ForegroundColor Green
Write-Host "OK: skip-worktree set on $Trader (checkout cannot replace file)" -ForegroundColor Green
Write-Host "safe_promote_to_live.ps1 clears skip-worktree only for branch promote."
