@echo off

setlocal EnableExtensions

REM Back-compat launcher — prefer Start_trader.cmd for paper/live.

REM   run_trader.cmd paper | live | paper-reset | schedule | tp | tl | tb



set "MODE=%~1"

if /I "%MODE%"=="" set "MODE=paper"

if /I "%MODE%"=="p" set "MODE=paper"

if /I "%MODE%"=="l" set "MODE=live"

if /I "%MODE%"=="tp" set "MODE=terminal-paper"

if /I "%MODE%"=="tl" set "MODE=terminal-live"

if /I "%MODE%"=="tb" set "MODE=terminal-both"

if /I "%MODE%"=="sched" set "MODE=schedule"

if /I "%MODE%"=="pr" set "MODE=paper-reset"



cd /d "%~dp0"



if /I "%MODE%"=="terminal-paper" goto :wt_paper

if /I "%MODE%"=="terminal-live" goto :wt_live

if /I "%MODE%"=="terminal-both" goto :wt_both

if /I "%MODE%"=="schedule" goto :schedule

if /I "%MODE%"=="paper" goto :delegate

if /I "%MODE%"=="live" goto :delegate

if /I "%MODE%"=="paper-reset" goto :delegate



echo ERROR: Unknown mode "%~1".

echo Use: Start_trader.cmd paper ^| live

echo Or:  run_trader.cmd schedule ^| terminal-paper ^| terminal-live

exit /b 1



:delegate

call "%~dp0Start_trader.cmd" %MODE%

exit /b %errorlevel%



:wt_common

set "WT=%LOCALAPPDATA%\Microsoft\WindowsApps\wt.exe"

if not exist "%WT%" set "WT=wt.exe"

exit /b 0



:wt_paper

call :wt_common

"%WT%" -p "ST Paper"

if errorlevel 1 goto :wt_fallback_paper

exit /b 0



:wt_live

call :wt_common

"%WT%" -p "ST Live"

if errorlevel 1 goto :wt_fallback_live

exit /b 0



:wt_both

call :wt_common

start "ST Paper" "%WT%" -p "ST Paper"

start "ST Live" "%WT%" -p "ST Live"

exit /b 0



:wt_fallback_paper

call "%~dp0Scripts\start_trader_window.cmd" paper

exit /b %errorlevel%



:wt_fallback_live

call "%~dp0Scripts\start_trader_window.cmd" live

exit /b %errorlevel%



:schedule

cd /d "%~dp0"
if exist "%~dp0vm_env.cmd" call "%~dp0vm_env.cmd"
if not defined TRADING_ROOT set "TRADING_ROOT=C:\Users\devuk\OneDrive\Coding Projects\Trading"

set "SCHED_LANE=paper"
if /I "%~2"=="live" set "SCHED_LANE=live"
if /I "%~2"=="paper" set "SCHED_LANE=paper"

set "LOCK_PY=%~dp0Scripts\trader_instance_lock.py"
set "CAL_PY=%~dp0Scripts\is_us_trading_day.py"
set "LOG_DIR=%~dp0logs"
if not exist "%LOG_DIR%" mkdir "%LOG_DIR%"

for /f "tokens=2 delims==" %%i in ('"wmic os get localdatetime /value"') do set "datetime=%%i"
set "TODAY=%datetime:~0,4%-%datetime:~4,2%-%datetime:~6,2%"
set "LOG_FILE=%LOG_DIR%\trader_%SCHED_LANE%_%TODAY%.log"

if /I "%SCHED_LANE%"=="live" (
    set "TRADING_ENV=live"
    set "TRADING_SETTINGS_DIR=%TRADING_ROOT%\live"
    set "DASHBOARD_S3_KEY=live-data.json"
    set "ALPACA_STRATEGY_OFFSET=0"
    title LIVE - Strategy Trader Scheduled
) else (
    set "TRADING_ENV=paper"
    set "TRADING_SETTINGS_DIR=%TRADING_ROOT%\paper"
    set "DASHBOARD_S3_KEY=data.json"
    set "ALPACA_STRATEGY_OFFSET=98985.32"
    title PAPER - Strategy Trader Scheduled
)

py "%CAL_PY%" %SCHED_LANE%
if errorlevel 2 (
    echo Scheduled start skipped — not a US trading day.
    endlocal & exit /b 0
)
if errorlevel 1 (
    echo Calendar check failed — trader not started.
    endlocal & exit /b 1
)

powershell -NoProfile -Command ^
  "& { py '%~dp0Scripts\run_trader_locked.py' 2>&1 | Tee-Object -FilePath '%LOG_FILE%' -Append }"

set "EXIT_CODE=%errorlevel%"
endlocal & exit /b %EXIT_CODE%

