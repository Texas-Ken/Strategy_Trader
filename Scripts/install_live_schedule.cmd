@echo off
REM Install live lane scheduler on Local PC (Strategy_Trader_Live worktree).
powershell -ExecutionPolicy Bypass -File "%~dp0install_trader_schedule.ps1" -Lane live -ProjectRoot "C:\Users\devuk\OneDrive\Coding Projects\Strategy_Trader_Live"
pause
