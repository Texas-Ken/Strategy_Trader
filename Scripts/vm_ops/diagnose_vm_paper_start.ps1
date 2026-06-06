# Paper VM — why paper did not start (read-only diagnostics).
# Run on the VM in PowerShell:
#   powershell -ExecutionPolicy Bypass -File C:\StrategyTrader\Strategy_Trader\Scripts\vm_ops\diagnose_vm_paper_start.ps1
#
# Optional: attempt manual start after checks (opens same path as Start_trader):
#   ...\diagnose_vm_paper_start.ps1 -TryStart

param([switch]$TryStart)

$ErrorActionPreference = "Continue"
$Repo = "C:\StrategyTrader\Strategy_Trader"
$TradingRoot = "C:\StrategyTrader\Trading"
$TaskName = "StrategyTrader_ScheduledPaperStart"
$fail = 0

function Step($title) { Write-Host "`n--- $title ---" -ForegroundColor Cyan }
function Ok($m)   { Write-Host "  OK: $m" -ForegroundColor Green }
function Warn($m)  { Write-Host "  WARN: $m" -ForegroundColor Yellow; $script:fail = [Math]::Max($script:fail, 1) }
function Bad($m)  { Write-Host "  FAIL: $m" -ForegroundColor Red; $script:fail = 2 }

Write-Host "`n=== PAPER VM START DIAGNOSTIC ===" -ForegroundColor White
Write-Host "  Time (local): $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss zzz')"
Write-Host "  Repo:         $Repo"

Step "1. Repo and vm_env.cmd"
if (-not (Test-Path "$Repo\Alpaca_Trader.py")) {
    Bad "Missing $Repo\Alpaca_Trader.py — wrong folder or incomplete deploy"
} else {
    Ok "Alpaca_Trader.py present"
}
$vmEnv = Join-Path $Repo "vm_env.cmd"
if (-not (Test-Path $vmEnv)) {
    Bad "Missing vm_env.cmd — TRADING_ROOT defaults to OneDrive path and settings will not load"
    Write-Host "       Fix: copy vm_env.cmd.example to vm_env.cmd and set TRADING_ROOT=$TradingRoot"
} else {
    Ok "vm_env.cmd exists"
    Get-Content $vmEnv | Where-Object { $_ -match '^\s*set\s+' } | ForEach-Object { Write-Host "       $_" }
}

Step "2. Paper settings (settings.enc)"
$paperDir = Join-Path $TradingRoot "paper"
$enc = Join-Path $paperDir "settings.enc"
if (-not (Test-Path $enc)) {
    Bad "Missing $enc"
} else {
    Ok "settings.enc found"
}
if ($env:TRADING_CONFIG_KEY) {
    Ok "TRADING_CONFIG_KEY is set in this shell"
} else {
    Warn "TRADING_CONFIG_KEY not set in PowerShell — vm_env.cmd must set it for scheduled/cmd starts"
}

Step "3. US trading day gate"
$calPy = Join-Path $Repo "Scripts\is_us_trading_day.py"
if (-not (Test-Path $calPy)) {
    Bad "Missing $calPy"
} else {
    $calCmd = "set TRADING_ENV=paper && py `"$calPy`" paper"
    if (Test-Path $vmEnv) { $calCmd = "call `"$vmEnv`" && $calCmd" }
    $out = cmd /c "cd /d `"$Repo`" && $calCmd" 2>&1
    $rc = $LASTEXITCODE
    Write-Host "  $out"
    switch ($rc) {
        0 { Ok "Trading day — calendar allows start" }
        2 { Warn "Not a trading day (weekend/holiday) — Start_trader and schedule will SKIP (exit 0, no window)" }
        default { Bad "Calendar/config error (exit $rc) — trader will NOT start until fixed" }
    }
}

Step "4. Process guard (duplicate trader?)"
$guardPy = Join-Path $Repo "Scripts\trader_process_guard.py"
if (Test-Path $guardPy) {
    $guardCmd = "set TRADING_ENV=paper && py `"$guardPy`" check paper"
    if (Test-Path $vmEnv) { $guardCmd = "call `"$vmEnv`" && $guardCmd" }
    cmd /c "cd /d `"$Repo`" && $guardCmd" 2>&1 | ForEach-Object { Write-Host "  $_" }
    $grc = $LASTEXITCODE
    if ($grc -eq 2) {
        Warn "Guard says trader already running — new start skipped (use status or stop old window)"
    } elseif ($grc -ne 0) {
        Bad "Process guard error (exit $grc)"
    } else {
        Ok "No Alpaca_Trader.py process detected"
    }
} else {
    Warn "trader_process_guard.py missing"
}

Step "5. Scheduled task (8:15 Mon–Fri)"
$task = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
if (-not $task) {
    Bad "Task '$TaskName' not installed"
    Write-Host "       Install: cd $Repo; powershell -ExecutionPolicy Bypass -File Scripts\install_trader_schedule.ps1"
} else {
    $info = Get-ScheduledTaskInfo -TaskName $TaskName
    Write-Host "  State:    $($task.State)"
    Write-Host "  Next:     $($info.NextRunTime)"
    Write-Host "  Last run: $($info.LastRunTime)"
    Write-Host "  Last rc:  $($info.LastTaskResult)"
    if ($task.State -ne "Ready") {
        Warn "Task state is $($task.State) (expected Ready)"
    }
    $who = (Get-CimInstance Win32_ComputerSystem).UserName
    Write-Host "  Logged on: $who"
    if (-not $who) {
        Warn "No interactive user — scheduled task uses LogonType Interactive; RDP login required at 8:15"
    }
}

Step "6. Today's schedule log"
$logDir = Join-Path $Repo "logs"
$today = Get-Date -Format "yyyy-MM-dd"
$logFile = Join-Path $logDir "trader_paper_$today.log"
if (Test-Path $logFile) {
    Ok "Log exists: $logFile"
    Write-Host "  --- tail ---"
    Get-Content $logFile -Tail 20 | ForEach-Object { Write-Host "    $_" }
} else {
    Warn "No log for today — schedule may not have run yet, or start failed before logging"
}

Step "7. Schwab startup probe (common crash)"
$schwabTok = Join-Path $paperDir "schwab_token.json"
if (-not (Test-Path $schwabTok)) {
    Warn "No schwab_token.json under paper — only matters if BAR_DATA_MODE=schwab"
} else {
  $probePy = Join-Path $env:TEMP "st_schwab_probe.py"
  @"
import os, sys
sys.path.insert(0, r'$Repo')
os.environ['TRADING_ENV'] = 'paper'
try:
    from config_loader import load_settings
    from schwab_data import run_startup_schwab_token_check
    s = load_settings()
    run_startup_schwab_token_check(s)
    print('SCHWAB_PROBE_OK')
except Exception as e:
    print('SCHWAB_PROBE_FAIL:', e)
    sys.exit(1)
"@ | Set-Content -Path $probePy -Encoding UTF8
  $probeCmd = "set TRADING_ENV=paper && py `"$probePy`""
  if (Test-Path $vmEnv) { $probeCmd = "call `"$vmEnv`" && $probeCmd" }
  $pout = cmd /c "cd /d `"$Repo`" && $probeCmd" 2>&1
  Remove-Item $probePy -ErrorAction SilentlyContinue
  $pout | ForEach-Object { Write-Host "  $_" }
  if ($pout -match "SCHWAB_PROBE_OK") { Ok "Schwab startup API check passed" }
  else { Bad "Schwab startup failed — trader exits right after banner (re-auth or hotfix schwab_data v1.0.7+)" }
}

Write-Host "`n=== SUMMARY ===" -ForegroundColor White
if ($fail -eq 0) {
    Write-Host "No obvious blocker found. Try manual start:"
    Write-Host "  cd $Repo"
    Write-Host "  Start_trader.cmd paper"
    Write-Host "Or force (ignore calendar): Start_trader.cmd paper --force"
} elseif ($fail -eq 1) {
    Write-Host "Warnings above — fix yellow items, then Start_trader.cmd paper"
} else {
    Write-Host "Blocking issue(s) above — fix red FAIL lines first"
    Write-Host "If VM zip is stale: Local PC Scripts\vm_ops\BUILD_VM_HOTFIX.cmd -> VM APPLY_HOTFIX.bat"
}

if ($TryStart) {
    Step "Manual start (TryStart)"
    Push-Location $Repo
    cmd /c "Start_trader.cmd paper"
    Pop-Location
}

exit $fail
