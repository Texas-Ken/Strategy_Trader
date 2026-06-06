param(
    [string]$ProjectRoot = "C:\StrategyTrader\Strategy_Trader"
)

$ErrorActionPreference = "Stop"
$Runner = Join-Path $ProjectRoot "run_trader.cmd"
$TaskName = "StrategyTrader_ScheduledPaperStart"

if (-not (Test-Path $Runner)) {
    Write-Error "Missing runner: $Runner"
}

$Existing = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
if ($Existing) {
    Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
    Write-Host "Removed existing task: $TaskName"
}

$Action = New-ScheduledTaskAction -Execute $Runner -Argument "schedule" -WorkingDirectory $ProjectRoot
$Trigger = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Monday,Tuesday,Wednesday,Thursday,Friday -At "8:15AM"
$Settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable
$Principal = New-ScheduledTaskPrincipal -UserId $env:USERNAME -LogonType Interactive -RunLevel Limited

Register-ScheduledTask -TaskName $TaskName -Action $Action -Trigger $Trigger -Settings $Settings -Principal $Principal -Description "Paper trader: Mon-Fri 8:15; skips US market holidays (Alpaca calendar)." | Out-Null

Write-Host "Installed: $TaskName"
Write-Host "  Run:     $Runner schedule"
Write-Host "  When:    Mon-Fri 8:15 AM (local); holidays skipped at runtime"
