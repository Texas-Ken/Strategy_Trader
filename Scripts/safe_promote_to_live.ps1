# Safe promote: main -> live branch + Strategy_Trader_Live worktree.
# Prevents the May-2026 class of loss (uncommitted trader + git checkout on Alpaca_Trader.py).
#
# Usage (from Strategy_Trader repo root):
#   powershell -ExecutionPolicy Bypass -File Scripts\safe_promote_to_live.ps1
#   powershell -ExecutionPolicy Bypass -File Scripts\safe_promote_to_live.ps1 -TagSuffix v2.22.27
#
# Requires: clean git status on main, VERSION committed on main, no file-path checkout on trader.

param(
    [string]$TagSuffix = "",
    [switch]$SkipBackup
)

$ErrorActionPreference = "Stop"
$PaperRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$Parent = Split-Path $PaperRoot -Parent
$LiveRoot = Join-Path $Parent "Strategy_Trader_Live"
$BackupRoot = Join-Path $Parent "Strategy_Trader_Backups"
$TraderFile = "Alpaca_Trader.py"

Set-Location $PaperRoot

function Get-TraderVersion {
    $line = Select-String -Path (Join-Path $PaperRoot $TraderFile) -Pattern '^\s*VERSION\s*=\s*"(?<ver>[^"]+)"' |
        Select-Object -First 1
    if (-not $line) { throw "Cannot read VERSION from $TraderFile" }
    return $line.Matches.Groups["ver"].Value
}

function Test-HeadTraderMatchesDisk {
    $diskVer = Get-TraderVersion
    $headRaw = git show "HEAD:$TraderFile" 2>$null
    if (-not $headRaw) {
        Write-Host "WARN: $TraderFile not in HEAD - commit before promote." -ForegroundColor Yellow
        return $false
    }
    $headLine = $headRaw | Select-String -Pattern '^\s*VERSION\s*=\s*"(?<ver>[^"]+)"' | Select-Object -First 1
    if (-not $headLine) { return $false }
    $headVer = $headLine.Matches.Groups["ver"].Value
    if ($headVer -ne $diskVer) {
        Write-Host "BLOCK: disk VERSION=$diskVer but HEAD VERSION=$headVer - commit on main first." -ForegroundColor Red
        return $false
    }
    return $true
}

function Save-PromoteBackup {
    $stamp = Get-Date -Format "yyyyMMdd_HHmmss"
    $destDir = Join-Path $BackupRoot "promote_$stamp"
    New-Item -ItemType Directory -Path $destDir -Force | Out-Null

    $traderPaper = Join-Path $PaperRoot $TraderFile
    $traderLive = Join-Path $LiveRoot $TraderFile
    Copy-Item $traderPaper (Join-Path $destDir "Alpaca_Trader_paper.py") -Force
    if (Test-Path $traderLive) {
        Copy-Item $traderLive (Join-Path $destDir "Alpaca_Trader_live_worktree.py") -Force
    }

    $manifest = @(
        "promote_backup_utc=$(Get-Date).ToUniversalTime().ToString('o')",
        "paper_root=$PaperRoot",
        "live_worktree=$LiveRoot",
        "paper_version=$(Get-TraderVersion)",
        "git_head=$(git rev-parse HEAD)",
        "git_branch=$(git branch --show-current)"
    )
    $manifest | Set-Content (Join-Path $destDir "manifest.txt") -Encoding UTF8

    # Lightweight snapshot of critical paths (not full repo - fast)
    $critical = @(
        "Alpaca_Trader.py", "trade_logger.py", "config_loader.py",
        "Dashboard\strategy_trader_dashboard.html", "Dashboard\live-dashboard.html",
        "deploy.py", "run_trader.cmd", "Live"
    )
    $snap = Join-Path $destDir "critical"
    New-Item -ItemType Directory -Path $snap -Force | Out-Null
    foreach ($rel in $critical) {
        $src = Join-Path $PaperRoot $rel
        if (Test-Path $src) {
            $target = Join-Path $snap $rel
            $parent = Split-Path $target -Parent
            if (-not (Test-Path $parent)) { New-Item -ItemType Directory -Path $parent -Force | Out-Null }
            Copy-Item $src $target -Recurse -Force -ErrorAction SilentlyContinue
        }
    }

    Write-Host "Backup written: $destDir" -ForegroundColor Green
    return $destDir
}

# --- guards ---
if (-not (Test-Path (Join-Path $PaperRoot ".git"))) {
    throw "Not a git repo: $PaperRoot"
}

$porcelain = git status --porcelain
if ($porcelain -match "\S") {
    Write-Host "BLOCK: Uncommitted changes on main. Commit first (never promote with a dirty tree)." -ForegroundColor Red
    git status -sb
    exit 2
}

if (-not (Test-HeadTraderMatchesDisk)) {
    exit 3
}

$version = Get-TraderVersion
if (-not $SkipBackup) {
    if (-not (Test-Path $BackupRoot)) { New-Item -ItemType Directory -Path $BackupRoot -Force | Out-Null }
    Save-PromoteBackup | Out-Null
}

# --- branch promote (branch checkout only - never file checkout on trader) ---
git update-index --no-skip-worktree $TraderFile
$env:STRATEGY_TRADER_GIT_SAFE = "1"
try {
$liveList = git branch --list live
if (-not $liveList) {
    Write-Host "Creating branch live from HEAD..."
    git branch live
}

$current = git branch --show-current
if ($current -ne "main" -and $current -ne "master") {
    Write-Host "WARN: current branch is '$current' (expected main)."
}

Write-Host "Merging main -> live..."
git checkout live
git merge main -m "Promote main to live ($version)"
git checkout main
} finally {
    Remove-Item Env:STRATEGY_TRADER_GIT_SAFE -ErrorAction SilentlyContinue
    git update-index --skip-worktree $TraderFile 2>$null
}

$tagName = if ($TagSuffix) { "live-$TagSuffix" } else { "live-$version" }
$existing = git tag --list $tagName
if (-not $existing) {
    git tag $tagName
    Write-Host "Tagged: $tagName"
}

# Refresh worktree if present
$setup = Join-Path $PaperRoot "Live\setup_live_worktree.ps1"
if (Test-Path $setup) {
    Write-Host "Refreshing Strategy_Trader_Live worktree..."
    & $setup
}

if (Test-Path (Join-Path $LiveRoot $TraderFile)) {
    $liveMatch = Select-String -Path (Join-Path $LiveRoot $TraderFile) -Pattern '^\s*VERSION\s*=\s*"(?<ver>[^"]+)"' | Select-Object -First 1
    $liveVer = $liveMatch.Matches.Groups["ver"].Value
    if ($liveVer -ne $version) {
        Write-Host "WARN: live worktree VERSION=$liveVer ne paper $version - check worktree." -ForegroundColor Yellow
    } else {
        Write-Host "OK: live worktree VERSION $liveVer matches main." -ForegroundColor Green
    }
}

Write-Host ""
Write-Host 'Safe promote complete. Never run: git checkout on Alpaca_Trader.py' -ForegroundColor Cyan
git -C $LiveRoot log -1 --oneline 2>$null
