# Desktop shortcut -> run_schwab_trader.cmd (visible LIVE shake-out window + Schwab icon)
#   powershell -ExecutionPolicy Bypass -File Scripts\create_schwab_trader_shortcut.ps1
param(
    [string]$ProjectRoot = $(Split-Path -Parent $PSScriptRoot),
    [string]$ShortcutName = "Schwab Trader.lnk"
)

$ErrorActionPreference = "Stop"
$Runner = Join-Path $ProjectRoot "run_schwab_trader.cmd"
if (-not (Test-Path -LiteralPath $Runner)) {
    Write-Error "Missing: $Runner"
}

function Ensure-SchwabIcon {
    param([string]$Root)
    $assets = Join-Path $Root "Assets"
    if (-not (Test-Path -LiteralPath $assets)) {
        New-Item -ItemType Directory -Path $assets -Force | Out-Null
    }
    $ico = Join-Path $assets "schwab_trader.ico"
    if (Test-Path -LiteralPath $ico) {
        return $ico
    }
    $urls = @(
        "https://www.schwab.com/favicon.ico",
        "https://client.schwab.com/favicon.ico"
    )
    foreach ($url in $urls) {
        try {
            Invoke-WebRequest -Uri $url -OutFile $ico -UseBasicParsing -TimeoutSec 30
            if ((Get-Item -LiteralPath $ico).Length -gt 200) {
                Write-Host "Downloaded icon: $ico"
                return $ico
            }
        } catch {
            Write-Warning "Icon download failed ($url): $_"
        }
    }
    # thinkorswim / Schwab desktop install (common on trading PCs)
    $candidates = @(
        "$env:LOCALAPPDATA\Programs\schwab\Schwab.exe",
        "$env:LOCALAPPDATA\Programs\Schwab\Schwab.exe",
        "${env:ProgramFiles}\Schwab\Schwab.exe",
        "${env:ProgramFiles(x86)}\Schwab\Schwab.exe"
    )
    foreach ($exe in $candidates) {
        if (Test-Path -LiteralPath $exe) {
            Write-Host "Using icon from: $exe"
            return "$exe,0"
        }
    }
    Write-Warning 'Schwab .ico not found - shortcut will use default icon. Re-run after network access.'
    return $null
}

$icon = Ensure-SchwabIcon -Root $ProjectRoot
$Desktop = [Environment]::GetFolderPath("Desktop")
$LinkPath = Join-Path $Desktop $ShortcutName

$Wsh = New-Object -ComObject WScript.Shell
$Sc = $Wsh.CreateShortcut($LinkPath)
$Sc.TargetPath = $Runner
$Sc.WorkingDirectory = $ProjectRoot
$Sc.WindowStyle = 1
$Sc.Description = 'Live_Schwab_Trader.py — live shake-out ($50 cap). Traders/schwab/live/ACTIVE.json. Stop: q + Enter.'
if ($icon) {
    if ($icon -like "*,*") {
        $Sc.IconLocation = $icon
    } else {
        $Sc.IconLocation = "$icon,0"
    }
}
$Sc.Save()

Write-Host "Created: $LinkPath"
Write-Host "  Target: $Runner"
if ($icon) { Write-Host "  Icon:   $icon" }
