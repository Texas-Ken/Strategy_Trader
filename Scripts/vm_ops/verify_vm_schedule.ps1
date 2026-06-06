# Paper VM — verify Task Scheduler (read-only unless -RunNow).
# Run in PowerShell on VM:
#   powershell -ExecutionPolicy Bypass -File C:\StrategyTrader\Setup\verify_vm_schedule.ps1
# Fire once (same as 8:15 task):
#   powershell -ExecutionPolicy Bypass -File ...\verify_vm_schedule.ps1 -RunNow

param([switch]$RunNow)

$ErrorActionPreference = "Stop"
$TaskName = "StrategyTrader_ScheduledPaperStart"
$Repo = "C:\StrategyTrader\Strategy_Trader"
$Runner = Join-Path $Repo "run_trader.cmd"
$LogDir = Join-Path $Repo "logs"

Write-Host "`n=== VM PAPER SCHEDULE VERIFY ===`n"

$task = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
if (-not $task) {
    Write-Host "FAIL: Task '$TaskName' not found."
    Write-Host "Install on VM:"
    Write-Host "  cd C:\StrategyTrader\Setup"
    Write-Host "  powershell -ExecutionPolicy Bypass -File install_trader_schedule.ps1 -ProjectRoot C:\StrategyTrader\Strategy_Trader"
    exit 1
}

$info = Get-ScheduledTaskInfo -TaskName $TaskName
$action = $task.Actions[0]
Write-Host "OK: Task exists: $TaskName"
Write-Host "  State:     $($task.State)"
Write-Host "  Next run:  $($info.NextRunTime)"
Write-Host "  Last run:  $($info.LastRunTime)"
Write-Host "  Last rc:   $($info.LastTaskResult)"
Write-Host "  Execute:   $($action.Execute)"
Write-Host "  Arguments: $($action.Arguments)"
Write-Host "  Work dir:  $($action.WorkingDirectory)"

$ok = $true
if ($action.Execute -ne $Runner) {
    Write-Host "FAIL: Execute should be $Runner"
    $ok = $false
}
if ($action.Arguments -notmatch "schedule\s+paper") {
    Write-Host "FAIL: Arguments should be 'schedule paper'"
    $ok = $false
}
if ($action.WorkingDirectory -ne $Repo) {
    Write-Host "WARN: WorkingDirectory is '$($action.WorkingDirectory)' (expected $Repo)"
}

$today = Get-Date -Format "yyyy-MM-dd"
$logFile = Join-Path $LogDir "trader_paper_$today.log"
Write-Host "`n  Log file:  $logFile"
if (Test-Path $logFile) {
    Write-Host "  Log tail:"
    Get-Content $logFile -Tail 8 | ForEach-Object { Write-Host "    $_" }
} else {
    Write-Host "  (no log yet for today — normal until first schedule run)"
}

if ($RunNow) {
    Write-Host "`n--- Running scheduled task now ---"
    Start-ScheduledTask -TaskName $TaskName
    Start-Sleep -Seconds 5
    $info2 = Get-ScheduledTaskInfo -TaskName $TaskName
    Write-Host "  Last run:  $($info2.LastRunTime)"
    Write-Host "  Last rc:   $($info2.LastTaskResult)  (0 = success)"
    if (Test-Path $logFile) {
        Write-Host "  Log tail after RunNow:"
        Get-Content $logFile -Tail 15 | ForEach-Object { Write-Host "    $_" }
    }
}

Write-Host ""
if ($ok) {
    Write-Host "SCHEDULE VERIFY PASSED"
    exit 0
}
Write-Host "SCHEDULE VERIFY FAILED — fix task action/paths"
exit 1
