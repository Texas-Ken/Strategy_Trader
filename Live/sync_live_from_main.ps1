# Merge latest main into live and refresh the Strategy_Trader_Live worktree.
# Run from paper repo after committing on main:
#   powershell -ExecutionPolicy Bypass -File Live\sync_live_from_main.ps1

$ErrorActionPreference = "Stop"
$PaperRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
Set-Location $PaperRoot

if ((git status --porcelain) -match "\S") {
    Write-Warning "main has uncommitted changes. Commit or stash first, then re-run."
    git status -sb
    exit 1
}

$liveBranch = (git branch --list live)
if (-not $liveBranch) {
    Write-Host "Creating branch live from main..."
    git branch live
}

Write-Host "Merging main -> live..."
git checkout live
git merge main -m "Promote main to live"
git checkout main

Write-Host "Done. Strategy_Trader_Live worktree is on branch live at:"
git -C (Join-Path (Split-Path $PaperRoot -Parent) "Strategy_Trader_Live") log -1 --oneline
