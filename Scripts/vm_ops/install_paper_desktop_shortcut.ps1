# Desktop shortcut matching local "Strategy Trader Paper" (green tab + leaf icon).
# Requires Windows Terminal (winget install Microsoft.WindowsTerminal).
#   powershell -ExecutionPolicy Bypass -File Scripts\vm_ops\install_paper_desktop_shortcut.ps1
#   powershell -ExecutionPolicy Bypass -File ... -Repo "C:\StrategyTrader\Strategy_Trader" -Vm

param(
    [string]$Repo = "C:\StrategyTrader\Strategy_Trader",
    [switch]$Vm
)

$ErrorActionPreference = "Stop"
$Repo = (Resolve-Path -LiteralPath $Repo).Path
$Merger = Join-Path (Split-Path $PSScriptRoot -Parent) "merge_wt_profiles.py"
if (-not $Merger) {
    $Merger = Join-Path $Repo "Scripts\merge_wt_profiles.py"
}

$WtExe = "$env:LOCALAPPDATA\Microsoft\WindowsApps\wt.exe"
if (-not (Test-Path -LiteralPath $WtExe)) {
    $wtCmd = Get-Command wt.exe -ErrorAction SilentlyContinue
    if ($wtCmd) { $WtExe = $wtCmd.Source }
}

if ($WtExe -and (Test-Path -LiteralPath $Merger)) {
    Push-Location (Split-Path $Merger -Parent)
    try {
        if ($Vm) {
            py $Merger --vm
        } else {
            py $Merger --paper-root $Repo
        }
        if ($LASTEXITCODE -ne 0) {
            Write-Warning "Windows Terminal profile merge failed - using cmd fallback shortcut."
            $WtExe = $null
        }
    } finally {
        Pop-Location
    }
} else {
    $WtExe = $null
}

$Desktop = [Environment]::GetFolderPath("Desktop")
$LinkName = "Strategy Trader Paper.lnk"
$LinkPath = Join-Path $Desktop $LinkName
$IconLocation = "imageres.dll,19"

$Shell = New-Object -ComObject WScript.Shell
$Shortcut = $Shell.CreateShortcut($LinkPath)

if ($WtExe -and (Test-Path -LiteralPath $WtExe)) {
    $Shortcut.TargetPath = $WtExe
    $Shortcut.Arguments = '-p "ST Paper"'
    $Shortcut.WorkingDirectory = $Repo
    $Shortcut.Description = "Strategy Trader paper (Windows Terminal, green tab)"
} else {
    $Launcher = Join-Path $Repo "Start_PAPER.cmd"
    if (-not (Test-Path -LiteralPath $Launcher)) {
        Write-Error "Need Windows Terminal or Start_PAPER.cmd in $Repo"
    }
    $Shortcut.TargetPath = $Launcher
    $Shortcut.Arguments = ""
    $Shortcut.WorkingDirectory = $Repo
    $Shortcut.Description = "Strategy Trader paper cmd fallback"
}

$Shortcut.IconLocation = $IconLocation
$Shortcut.WindowStyle = 1
$Shortcut.Save()

# Remove duplicate shortcut name if present
$Alt = Join-Path $Desktop "PAPER - Strategy Trader.lnk"
if ((Test-Path -LiteralPath $Alt) -and ($Alt -ne $LinkPath)) {
    Remove-Item -LiteralPath $Alt -Force -ErrorAction SilentlyContinue
    Write-Host "Removed old shortcut: $Alt"
}

Write-Host "Created: $LinkPath"
Write-Host "Icon:    $IconLocation"
if ($WtExe) {
    Write-Host "Launch:  Windows Terminal profile ST Paper (green tab)"
} else {
    Write-Host "Install Windows Terminal on VM, then re-run this script for green tab."
    Write-Host "  winget install -e --id Microsoft.WindowsTerminal"
}
