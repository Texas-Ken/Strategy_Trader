# Install weekday scheduled trader start (8:15 AM local = CT if TZ is Central).
# Skips weekends + NYSE holidays via run_trader.cmd schedule.
#
#   Paper (default, paper repo root):
#     powershell -ExecutionPolicy Bypass -File Scripts\install_trader_schedule.ps1
#
#   Live (Local PC — use live worktree root):
#     powershell -ExecutionPolicy Bypass -File Scripts\install_trader_schedule.ps1 -Lane live -ProjectRoot "C:\Users\devuk\OneDrive\Coding Projects\Strategy_Trader_Live"

param(
    [ValidateSet("paper", "live")]
    [string]$Lane = "paper",
    [string]$ProjectRoot = $(Split-Path -Parent $PSScriptRoot)
)

$ErrorActionPreference = "Stop"
$Runner = Join-Path $ProjectRoot "run_trader.cmd"
$TaskName = if ($Lane -eq "live") { "StrategyTrader_ScheduledLiveStart" } else { "StrategyTrader_ScheduledPaperStart" }
$Argument = "schedule $Lane"

if (-not (Test-Path $Runner)) {
    Write-Error "Missing runner: $Runner"
}

$Existing = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
if ($Existing) {
    Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
    Write-Host "Removed existing task: $TaskName"
}

$Action = New-ScheduledTaskAction -Execute $Runner -Argument $Argument -WorkingDirectory $ProjectRoot
$Trigger = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Monday,Tuesday,Wednesday,Thursday,Friday -At "8:15AM"
$Settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable
$Principal = New-ScheduledTaskPrincipal -UserId $env:USERNAME -LogonType Interactive -RunLevel Limited

$Desc = "$Lane trader: Mon-Fri 8:15; skips US market holidays (Alpaca calendar)."
Register-ScheduledTask -TaskName $TaskName -Action $Action -Trigger $Trigger -Settings $Settings -Principal $Principal -Description $Desc | Out-Null

Write-Host "Installed: $TaskName"
Write-Host "  Root:    $ProjectRoot"
Write-Host "  Run:     $Runner $Argument"
Write-Host "  When:    Mon-Fri 8:15 AM (local); holidays skipped at runtime"
Write-Host "  Manual:  py Scripts\is_us_trading_day.py $Lane"
