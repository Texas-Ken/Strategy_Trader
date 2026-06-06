# Creates ../Strategy_Trader_Live as a git worktree on branch `live`.
# Run from Strategy_Trader repo root (paper/main):
#   powershell -ExecutionPolicy Bypass -File Live\setup_live_worktree.ps1

$ErrorActionPreference = "Stop"
$PaperRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$LiveRoot  = Join-Path (Split-Path $PaperRoot -Parent) "Strategy_Trader_Live"

Set-Location $PaperRoot

if (-not (Test-Path ".git")) {
    Write-Error "Not a git repository: $PaperRoot"
}

$hasLive = (git branch --list live) -match "live"
if (-not $hasLive) {
    Write-Host "Creating branch 'live' from current HEAD (main)..."
    git branch live
}

if (Test-Path $LiveRoot) {
    $wtList = git worktree list 2>$null
    $isWt = $wtList -match ([regex]::Escape($LiveRoot))
    if (-not $isWt) {
        $bak = "${LiveRoot}_pre_worktree"
        if (Test-Path $bak) { Remove-Item $bak -Recurse -Force }
        Write-Host "Moving non-worktree folder to $bak ..."
        Move-Item $LiveRoot $bak -Force
        Write-Host "Adding worktree: $LiveRoot (branch live)..."
        git worktree add $LiveRoot live
    } else {
        Write-Host "Worktree already exists: $LiveRoot"
    }
} else {
    Write-Host "Adding worktree: $LiveRoot (branch live)..."
    git worktree add $LiveRoot live
}

$src = Join-Path $PaperRoot "run_trader.cmd"
$dest = Join-Path $LiveRoot "run_trader.cmd"
Copy-Item $src $dest -Force
Write-Host "Installed: $dest (run: run_trader.cmd live)"

Write-Host ""
Write-Host "Next:"
Write-Host "  1. Live folder: $LiveRoot"
Write-Host "  2. Copy .env with TRADING_ENV=live and live Alpaca keys (see .env.example)"
Write-Host "  3. Set ALPACA_STRATEGY_OFFSET for funded live account in Alpaca_Trader.py on live branch"
Write-Host "  4. Run: $dest live"
Write-Host "  5. Dashboard: https://sweetstrategytrader.com/live-dashboard.html"
