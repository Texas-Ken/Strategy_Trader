# Desktop: build VM deploy zip + upload to S3 (no secrets).
#   powershell -ExecutionPolicy Bypass -File Scripts\package_vm_deploy.ps1

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$Manifest = Join-Path $PSScriptRoot "vm_copy_manifest.txt"
$OutDir = Join-Path $Root "Temp"
$Staging = Join-Path $env:TEMP "StrategyTrader-vm-staging"
$Zip = Join-Path $OutDir "StrategyTrader-vm-deploy.zip"
$Bucket = "sweetstrategytrader.com"
$S3Key = "deploy/StrategyTrader-vm-deploy.zip"

if (Test-Path $Staging) { Remove-Item $Staging -Recurse -Force }
New-Item -ItemType Directory -Path $Staging, $OutDir -Force | Out-Null

Get-Content $Manifest | ForEach-Object {
    $line = $_.Trim()
    if (-not $line -or $line.StartsWith("#")) { return }
    $src = Join-Path $Root $line
    if (-not (Test-Path $src)) {
        Write-Warning "Skip missing: $line"
        return
    }
    $dest = Join-Path $Staging $line
    $parent = Split-Path $dest -Parent
    if ($parent -and -not (Test-Path $parent)) {
        New-Item -ItemType Directory -Path $parent -Force | Out-Null
    }
    Copy-Item $src $dest -Force
}

if (Test-Path $Zip) { Remove-Item $Zip -Force }
Compress-Archive -Path (Join-Path $Staging "*") -DestinationPath $Zip -Force
Write-Host "Zip: $Zip ($((Get-Item $Zip).Length) bytes)"

aws s3 cp $Zip "s3://$Bucket/$S3Key" --content-type application/zip
$Url = aws s3 presign "s3://$Bucket/$S3Key" --expires-in 7200 --region us-east-1
Write-Host ""
Write-Host "ZIP on this PC: $Zip"
Write-Host "Easiest: RDP -> copy that zip to VM C:\StrategyTrader\"
Write-Host ""
Write-Host "Or on VM PowerShell (inside RDP only):"
Write-Host @'

New-Item -ItemType Directory -Force -Path C:\StrategyTrader | Out-Null
$zip = "C:\StrategyTrader\StrategyTrader-vm-deploy.zip"
Invoke-WebRequest -Uri "PRESIGN_URL" -OutFile $zip -UseBasicParsing -MaximumRedirection 10
Expand-Archive -Path $zip -DestinationPath C:\StrategyTrader\Strategy_Trader -Force
copy C:\StrategyTrader\Strategy_Trader\vm_env.cmd.example C:\StrategyTrader\Strategy_Trader\vm_env.cmd
'@.Replace("PRESIGN_URL", $Url)
