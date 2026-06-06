# Paper VM layout (Local PC builds zips; Paper VM never edits Strategy_Trader with setup tools)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$OpsDir = Join-Path $Root "Scripts\vm_ops"
$Manifest = Join-Path $OpsDir "vm_setup_manifest.txt"
$OutDir = Join-Path $Root "Temp"
$Staging = Join-Path $env:TEMP "StrategyTrader-vm-setup-staging"
$Zip = Join-Path $OutDir "StrategyTrader-vm-setup.zip"

if (Test-Path $Staging) { Remove-Item $Staging -Recurse -Force }
New-Item -ItemType Directory -Path $Staging, $OutDir -Force | Out-Null

Get-Content $Manifest | ForEach-Object {
    $line = $_.Trim()
    if (-not $line -or $line.StartsWith("#")) { return }
    $src = Join-Path $OpsDir $line
    if (-not (Test-Path $src)) {
        Write-Warning "Skip missing: $line"
        return
    }
    Copy-Item $src (Join-Path $Staging $line) -Force
}

if (Test-Path $Zip) { Remove-Item $Zip -Force }
Compress-Archive -Path (Join-Path $Staging "*") -DestinationPath $Zip -Force
Write-Host "Ops zip: $Zip"
Write-Host "VM: extract to C:\StrategyTrader\Setup\"
