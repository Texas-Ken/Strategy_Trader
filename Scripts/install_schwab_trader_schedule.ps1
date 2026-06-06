# Install weekday Schwab trader start (Mon-Fri 8:15 AM local).
# Removes Alpaca paper/live scheduled tasks and registers Schwab instead.
#
#   powershell -ExecutionPolicy Bypass -File Scripts\install_schwab_trader_schedule.ps1

param(
    [string]$ProjectRoot = $(Split-Path -Parent $PSScriptRoot),
    [string]$At = "8:15AM"
)

$ErrorActionPreference = "Stop"
$Runner = Join-Path $ProjectRoot "run_schwab_trader.cmd"
$TaskName = "StrategyTrader_ScheduledSchwabStart"
$AlpacaTasks = @("StrategyTrader_ScheduledPaperStart", "StrategyTrader_ScheduledLiveStart")

if (-not (Test-Path $Runner)) {
    Write-Error "Missing runner: $Runner"
}

foreach ($old in $AlpacaTasks) {
    $existing = Get-ScheduledTask -TaskName $old -ErrorAction SilentlyContinue
    if ($existing) {
        Unregister-ScheduledTask -TaskName $old -Confirm:$false
        Write-Host "Removed Alpaca task: $old"
    }
}

$Existing = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
if ($Existing) {
    Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
    Write-Host "Removed existing task: $TaskName"
}

$Action = New-ScheduledTaskAction -Execute $Runner -Argument "schedule" -WorkingDirectory $ProjectRoot
$Trigger = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Monday,Tuesday,Wednesday,Thursday,Friday -At $At
$Settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable
$Principal = New-ScheduledTaskPrincipal -UserId $env:USERNAME -LogonType Interactive -RunLevel Limited

$Desc = "Schwab live shake-out: Mon-Fri $At; NYSE holiday skip; opens trader window (--loop --execute)."
Register-ScheduledTask -TaskName $TaskName -Action $Action -Trigger $Trigger -Settings $Settings -Principal $Principal -Description $Desc | Out-Null

Write-Host "Installed: $TaskName"
Write-Host "  Root:    $ProjectRoot"
Write-Host "  Run:     $Runner schedule"
Write-Host "  When:    Mon-Fri $At (local); weekends/holidays skipped at runtime"
Write-Host "  Manual:  double-click run_schwab_trader.cmd or Desktop shortcut"
