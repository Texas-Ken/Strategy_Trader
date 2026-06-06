@echo off
cd /d C:\StrategyTrader\Strategy_Trader
if not exist "%~dp0install_paper_desktop_shortcut.ps1" (
    echo Copy install_paper_desktop_shortcut.ps1 and merge_wt_profiles.py to VM first.
    pause
    exit /b 1
)
powershell -ExecutionPolicy Bypass -File "%~dp0install_paper_desktop_shortcut.ps1" -Vm
pause
