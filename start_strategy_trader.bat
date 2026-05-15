@echo off
REM ===============================================================
REM  start_strategy_trader.bat
REM  Version: 1.0.0
REM  Date:    2026-05-14
REM  Author:  Ken + Claude AI
REM
REM  Wrapper that launches Alpaca_Trader.py in a visible cmd window.
REM  Designed to be called by Windows Task Scheduler at 8:25 AM Mon-Fri.
REM
REM  What it does:
REM    1. cd to the Strategy_Trader project folder
REM    2. Print a startup banner with timestamp
REM    3. Launch py Alpaca_Trader.py with output tee'd to a daily log
REM    4. On exit (clean or crash), keep window open so the operator
REM       can read any error before the desktop clears it
REM
REM  Tee behaviour:
REM    Windows cmd has no native tee, so we use PowerShell's Tee-Object.
REM    Output appears in the terminal AND is appended to:
REM      logs\trader_YYYY-MM-DD.log
REM    This means stdout + stderr both stream live to the window and
REM    persist to disk for later review.
REM
REM  Q to quit gracefully:
REM    The trader supports q+Enter for graceful shutdown (positions
REM    kept open). Type it in this window when ready to stop.
REM    Ctrl+C still triggers emergency unwind of all positions.
REM ===============================================================

setlocal

REM ── Configuration ──────────────────────────────────────────────
set "PROJECT_DIR=C:\Users\devuk\OneDrive\Coding Projects\Strategy_Trader"
set "TRADER_SCRIPT=Alpaca_Trader.py"
set "LOG_DIR=%PROJECT_DIR%\logs"
set "PYTHON_CMD=py"

REM ── Set window title so you can see it in the taskbar ──────────
title Strategy Trader - Auto-Start

REM ── Ensure log directory exists ────────────────────────────────
if not exist "%LOG_DIR%" mkdir "%LOG_DIR%"

REM ── Build daily log filename: trader_2026-05-14.log ────────────
for /f "tokens=2 delims==" %%i in ('"wmic os get localdatetime /value"') do set datetime=%%i
set "TODAY=%datetime:~0,4%-%datetime:~4,2%-%datetime:~6,2%"
set "LOG_FILE=%LOG_DIR%\trader_%TODAY%.log"

REM ── Banner ─────────────────────────────────────────────────────
echo.
echo ===============================================================
echo  Strategy Trader Auto-Start
echo  Date     : %TODAY%
echo  Time     : %time%
echo  Log file : %LOG_FILE%
echo  Project  : %PROJECT_DIR%
echo ===============================================================
echo.

REM ── Switch to project directory ────────────────────────────────
cd /d "%PROJECT_DIR%"
if errorlevel 1 (
    echo ERROR: Could not cd to project directory.
    echo Path: %PROJECT_DIR%
    echo.
    pause
    exit /b 1
)

REM ── Launch trader with tee'd output ────────────────────────────
REM  PowerShell pipeline:
REM    py Alpaca_Trader.py 2>&1   - merge stderr into stdout
REM    | Tee-Object -Append       - write to log AND pass through
echo Launching trader...
echo (Type q+Enter for graceful exit. Ctrl+C for emergency unwind.)
echo.

powershell -NoProfile -Command ^
  "& { %PYTHON_CMD% %TRADER_SCRIPT% 2>&1 | Tee-Object -FilePath '%LOG_FILE%' -Append }"

REM ── Capture exit code BEFORE any subsequent command resets it ──
set "EXIT_CODE=%errorlevel%"

REM ── Post-exit banner ───────────────────────────────────────────
echo.
echo ===============================================================
echo  Trader exited with code %EXIT_CODE% at %time%
echo  Log saved to: %LOG_FILE%
echo ===============================================================
echo.
echo Window kept open so you can review output.
echo Press any key to close...
pause >nul

endlocal
exit /b %EXIT_CODE%
