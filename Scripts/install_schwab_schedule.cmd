@echo off
cd /d "%~dp0.."
powershell -ExecutionPolicy Bypass -File "%~dp0install_schwab_trader_schedule.ps1" -ProjectRoot "%CD%"
pause
