@echo off
setlocal EnableExtensions
cd /d "%~dp0"
echo.
echo === Apply VM paper keys + desktop shortcut ===
echo.

where py >nul 2>&1
if errorlevel 1 (
    echo ERROR: Python not found on VM
    pause
    exit /b 1
)

py "%~dp0seed_vm_keys.py"
if errorlevel 1 (
    pause
    exit /b 1
)

powershell -ExecutionPolicy Bypass -File "%~dp0install_paper_desktop_shortcut.ps1"
if errorlevel 1 (
    pause
    exit /b 1
)

echo.
echo === DONE ===
echo Desktop: double-click "PAPER - Strategy Trader"
echo Or: cd C:\StrategyTrader\Strategy_Trader ^&^& Start_trader.cmd paper
echo.
echo Stop paper on your PC before running on VM.
pause
exit /b 0
