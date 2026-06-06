@echo off
setlocal EnableExtensions
cd /d "%~dp0..\.."
set "TEMP_DIR=%CD%\Temp"
set "INBOUND=C:\StrategyTrader\inbound"

echo.
echo === PREPARE PAPER VM (Local PC only) ===
echo.

py Scripts\vm_ops\build_vm_key_bundle.py
if errorlevel 1 goto :fail

powershell -ExecutionPolicy Bypass -File Scripts\package_vm_deploy.ps1
if errorlevel 1 goto :fail

powershell -ExecutionPolicy Bypass -File Scripts\package_vm_setup.ps1
if errorlevel 1 goto :fail

echo.
echo Copy these 3 files into Paper VM folder:  %INBOUND%
echo   VM_KEY_BUNDLE.zip
echo   StrategyTrader-vm-deploy.zip
echo   StrategyTrader-vm-setup.zip
echo.
echo On Paper VM:
echo   1. Paste zips into %INBOUND%
echo   2. Extract StrategyTrader-vm-setup.zip to C:\StrategyTrader\Setup
echo   3. Double-click C:\StrategyTrader\Setup\VM_FINISH_SETUP.bat
echo.
explorer "%TEMP_DIR%"
exit /b 0

:fail
echo BUILD FAILED
pause
exit /b 1
