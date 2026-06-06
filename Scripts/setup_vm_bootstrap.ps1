# Run ON the paper VM (RDP) after repo is at C:\StrategyTrader\Strategy_Trader
#   powershell -ExecutionPolicy Bypass -File C:\StrategyTrader\Strategy_Trader\Scripts\setup_vm_bootstrap.ps1

$ErrorActionPreference = "Stop"
$Repo = if ($env:STRATEGY_TRADER_REPO) { $env:STRATEGY_TRADER_REPO } else { "C:\StrategyTrader\Strategy_Trader" }
$TradingRoot = if ($env:TRADING_ROOT) { $env:TRADING_ROOT } else { "C:\StrategyTrader\Trading" }

Write-Host "Strategy Trader VM bootstrap"
Write-Host "  Repo:         $Repo"
Write-Host "  TRADING_ROOT: $TradingRoot"

if (-not (Test-Path $Repo)) {
    Write-Error "Repo not found. Copy Strategy_Trader to $Repo first."
}

New-Item -ItemType Directory -Force -Path $TradingRoot, "$TradingRoot\paper", "$Repo\logs" | Out-Null

$vmEnv = Join-Path $Repo "vm_env.cmd"
$example = Join-Path $Repo "vm_env.cmd.example"
if (-not (Test-Path $vmEnv) -and (Test-Path $example)) {
    Copy-Item $example $vmEnv
    Write-Host "Created vm_env.cmd from example — edit TRADING_ROOT if needed."
}

$py = Get-Command py -ErrorAction SilentlyContinue
if (-not $py) {
    Write-Host "Python not found. Install: winget install Python.Python.3.11"
    Write-Host "Then re-run this script."
    exit 2
}

Push-Location $Repo
py --version
py -m pip install --upgrade pip
py -m pip install -r requirements.txt

Write-Host ""
Write-Host "Checking calendar (holiday should SKIP on non-session days):"
$env:TRADING_ROOT = $TradingRoot
$env:TRADING_SETTINGS_DIR = "$TradingRoot\paper"
$env:TRADING_ENV = "paper"
py Scripts\is_us_trading_day.py paper

Write-Host ""
Write-Host "Gates (copy Trading\paper\settings.enc + Schwab token before expecting green):"
Write-Host "  py session_review.py"
Write-Host "  py test_suite.py"
Write-Host ""
Write-Host "DO NOT start trader until desktop paper is stopped."
Write-Host "  Start_trader.cmd status paper"
Write-Host "  Start_trader.cmd paper   (session day only)"
Pop-Location
