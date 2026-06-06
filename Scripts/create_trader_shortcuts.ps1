# Install desktop shortcuts for versioned traders.
#   powershell -ExecutionPolicy Bypass -File Scripts\create_trader_shortcuts.ps1

$ErrorActionPreference = "Stop"
$PaperRoot = Split-Path -Parent $PSScriptRoot
$LiveRoot  = Join-Path (Split-Path -Parent $PaperRoot) "Strategy_Trader_Live"
$Desktop   = [Environment]::GetFolderPath("Desktop")
$Wsh       = New-Object -ComObject WScript.Shell

function New-TraderShortcut {
    param(
        [string]$Name,
        [string]$Target,
        [string]$WorkDir,
        [string]$Description,
        [string]$Icon = $null
    )
    $Link = $Wsh.CreateShortcut((Join-Path $Desktop $Name))
    $Link.TargetPath = $Target
    $Link.WorkingDirectory = $WorkDir
    $Link.Description = $Description
    if ($Icon) { $Link.IconLocation = $Icon }
    $Link.Save()
    Write-Host "Created: $Name -> $Target"
}

$paperCmd = Join-Path $PaperRoot "Start_PAPER.cmd"
$liveCmd  = Join-Path $PaperRoot "Start_LIVE.cmd"
$schwabCmd = Join-Path $PaperRoot "run_schwab_trader.cmd"
$paperSchwab = Join-Path $PaperRoot "Paper_Schwab_Trader.py"

if (-not (Test-Path $paperCmd)) { Write-Error "Missing $paperCmd" }
if (-not (Test-Path $liveCmd))  { Write-Error "Missing $liveCmd" }
if (-not (Test-Path $schwabCmd)) { Write-Error "Missing $schwabCmd" }

New-TraderShortcut -Name "ST Paper Alpaca.lnk" -Target $paperCmd -WorkDir $PaperRoot `
    -Description "Paper_Alpaca_Trader (N+1) via Traders/alpaca/paper/ACTIVE.json"

New-TraderShortcut -Name "ST Live Alpaca.lnk" -Target $liveCmd -WorkDir $PaperRoot `
    -Description "Live_Alpaca_Trader (N) via Strategy_Trader_Live Traders/alpaca/live/ACTIVE.json"

New-TraderShortcut -Name "Schwab Trader LIVE.lnk" -Target $schwabCmd -WorkDir $PaperRoot `
    -Description "Live_Schwab_Trader.py --loop --execute (Traders/schwab/live/ACTIVE.json)"

if (Test-Path $paperSchwab) {
    New-TraderShortcut -Name "ST Paper Schwab.lnk" -Target "py.exe" -WorkDir $PaperRoot `
        -Description "Paper_Schwab_Trader dry-run (Traders/schwab/paper/ACTIVE.json)"
    # Fix py.exe shortcut arguments
    $link = $Wsh.CreateShortcut((Join-Path $Desktop "ST Paper Schwab.lnk"))
    $link.Arguments = "-u Paper_Schwab_Trader.py --loop"
    $link.Save()
}

Write-Host "Done. Desktop shortcuts use Paper_/Live_ launchers and ACTIVE.json registry."
