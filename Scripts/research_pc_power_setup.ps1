# Run once on Research Local PC #2 as Administrator
#   powershell -ExecutionPolicy Bypass -File Scripts\research_pc_power_setup.ps1
#
# Goals: no hibernate/sleep during backtest runs; reduce surprise reboots from Windows Update.

#Requires -RunAsAdministrator

$ErrorActionPreference = "Stop"

Write-Host "=== Strategy Trader — Research PC power + update hardening ===" -ForegroundColor Cyan

Write-Host "`n[1] Disable hibernate and AC sleep..."
powercfg /hibernate off
powercfg -change -standby-timeout-ac 0
powercfg -change -hibernate-timeout-ac 0
powercfg -change -disk-timeout-ac 0
# Monitor may dim; PC stays awake
powercfg -change -monitor-timeout-ac 30
Write-Host "  Done. Verify: powercfg /a"

Write-Host "`n[2] High performance plan (optional)..."
try {
    powercfg /setactive 8c5e7fda-e8bf-4a96-9a85-a6e23a8c635c
    Write-Host "  High performance power plan active."
} catch {
    Write-Host "  Skip: could not set high performance plan."
}

Write-Host "`n[3] Windows Update — no auto-reboot while logged on..."
New-Item -Path "HKLM:\SOFTWARE\Policies\Microsoft\Windows\WindowsUpdate\AU" -Force | Out-Null
Set-ItemProperty -Path "HKLM:\SOFTWARE\Policies\Microsoft\Windows\WindowsUpdate\AU" -Name "NoAutoRebootWithLoggedOnUsers" -Value 1 -Type DWord
Write-Host "  Policy set (requires reboot to fully apply some policies)."

Write-Host "`n[4] MANUAL (Settings app) — do these now:"
Write-Host "  • Settings → Time & language → Time zone: (UTC-06:00) Central Time"
Write-Host "  • Settings → Windows Update → Pause updates: 1 week (pilot)"
Write-Host "  • Settings → Windows Update → Advanced → Active hours: 8:00 AM – 6:00 PM"
Write-Host "  • Settings → System → Power → Sleep: Never (plugged in)"

Write-Host "`n=== Done. Reboot once, then leave PC plugged in for weekend runs. ===" -ForegroundColor Green
