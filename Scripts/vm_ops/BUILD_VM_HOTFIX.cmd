@echo off
cd /d "%~dp0..\.."
py Scripts\vm_ops\build_vm_hotfix_zip.py
if errorlevel 1 pause
else explorer /select,"%CD%\Temp\StrategyTrader-VM-HOTFIX.zip"
exit /b %ERRORLEVEL%
