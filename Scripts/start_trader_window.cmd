@echo off
setlocal EnableExtensions
REM Dedicated console window for Alpaca_Trader (no Windows Terminal required).
REM   Scripts\start_trader_window.cmd paper
REM   Scripts\start_trader_window.cmd live

set "LANE=%~1"
if /I not "%LANE%"=="paper" if /I not "%LANE%"=="live" (
    echo Usage: start_trader_window.cmd paper ^| live
    exit /b 1
)

set "SCRIPTS=%~dp0"
set "PAPER_ROOT=%SCRIPTS%.."
for %%I in ("%PAPER_ROOT%") do set "PAPER_ROOT=%%~fI"

if /I "%LANE%"=="paper" (
    cd /d "%PAPER_ROOT%"
    start "PAPER - Strategy Trader" cmd /k "cd /d %PAPER_ROOT% && call Start_PAPER.cmd"
    exit /b 0
)

set "LIVE_ROOT=%PAPER_ROOT%\..\Strategy_Trader_Live"
for %%I in ("%LIVE_ROOT%") do set "LIVE_ROOT=%%~fI"
if not exist "%LIVE_ROOT%\run_trader.cmd" (
    echo ERROR: Live worktree not found: %LIVE_ROOT%
    echo Run: powershell -ExecutionPolicy Bypass -File Live\setup_live_worktree.ps1
    exit /b 1
)
start "LIVE - Strategy Trader" cmd /k "cd /d %LIVE_ROOT% && Start_trader.cmd live"
exit /b 0
