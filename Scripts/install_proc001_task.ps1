# Install PROC-001: weekday session review at 8:20 AM (local time = CT if machine TZ is Central)
# Run: powershell -ExecutionPolicy Bypass -File Scripts\install_proc001_task.ps1

$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $PSScriptRoot
$Runner = Join-Path $ProjectRoot "run_session_review.cmd"
$TaskName = "StrategyTrader_PROC001_SessionReview"

if (-not (Test-Path $Runner)) {
    Write-Error "Missing runner: $Runner"
}

$Existing = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
if ($Existing) {
    Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
    Write-Host "Removed existing task: $TaskName"
}

$Action = New-ScheduledTaskAction -Execute $Runner -WorkingDirectory $ProjectRoot
$Trigger = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Monday,Tuesday,Wednesday,Thursday,Friday -At "8:20AM"
$Settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable
$Principal = New-ScheduledTaskPrincipal -UserId $env:USERNAME -LogonType Interactive -RunLevel Limited

Register-ScheduledTask -TaskName $TaskName -Action $Action -Trigger $Trigger -Settings $Settings -Principal $Principal -Description "PROC-001: py session_review.py before market; fail = no trade until green." | Out-Null

Write-Host "Installed: $TaskName"
Write-Host "  Run:     $Runner"
Write-Host "  When:    Mon-Fri 8:20 AM (local system time)"
Write-Host "  Logs:    $ProjectRoot\logs\session_review_YYYY-MM-DD.log"
Write-Host ""
Write-Host "Verify: Get-ScheduledTask -TaskName $TaskName | Format-List"
Write-Host "Manual: $Runner"
