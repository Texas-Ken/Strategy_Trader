@echo off
setlocal EnableExtensions

REM Start_trader.cmd paper | live [--force] | paper-reset | status paper|live
REM Manual start: always runs (market-closed idle loop inside trader). Scheduled start
REM (run_trader.cmd schedule) still uses is_us_trading_day.py for Mon-Fri holidays.

set "FORCE=0"
set "LANE=%~1"
if /I "%LANE%"=="--force" (
    set "FORCE=1"
    set "LANE=%~2"
) else if /I "%~2"=="--force" (
    set "FORCE=1"
)

if /I "%LANE%"=="" (
    echo Usage: Start_trader.cmd paper ^| live [--force] ^| paper-reset ^| status paper^|live
    exit /b 1
)

set "LANE_CD=paper"
if /I "%LANE%"=="live" set "LANE_CD=live"
if /I "%LANE%"=="l" set "LANE_CD=live"
if /I "%LANE%"=="paper" set "LANE_CD=paper"
if /I "%LANE%"=="p" set "LANE_CD=paper"
if /I "%LANE%"=="paper-reset" set "LANE_CD=paper"
if /I "%LANE%"=="status" set "LANE_CD=%~2"
if /I "%LANE_CD%"=="p" set "LANE_CD=paper"
if /I "%LANE_CD%"=="l" set "LANE_CD=live"

set "INV=%~dp0"
if exist "%INV%Live_Alpaca_Trader.py" (
    set "LIVE_ROOT=%INV%"
    set "PAPER_ROOT=%INV%..\Strategy_Trader"
) else if exist "%INV%..\Strategy_Trader_Live\Live_Alpaca_Trader.py" (
    set "PAPER_ROOT=%INV%"
    set "LIVE_ROOT=%INV%..\Strategy_Trader_Live"
) else if exist "%INV%..\Strategy_Trader_Live\Alpaca_Trader.py" (
    set "PAPER_ROOT=%INV%"
    set "LIVE_ROOT=%INV%..\Strategy_Trader_Live"
) else if exist "%INV%..\Strategy_Trader_Live\Alpaca_Trader.py" (
    set "PAPER_ROOT=%INV%"
    set "LIVE_ROOT=%INV%..\Strategy_Trader_Live"
) else (
    set "LIVE_ROOT=%INV%"
    set "PAPER_ROOT=%INV%..\Strategy_Trader"
)

if /I "%LANE_CD%"=="live" (
    if not exist "%LIVE_ROOT%\Live_Alpaca_Trader.py" if not exist "%LIVE_ROOT%\Alpaca_Trader.py" (
        echo ERROR: Live folder not found or missing Live_Alpaca_Trader.py: %LIVE_ROOT%
        exit /b 1
    )
    cd /d "%LIVE_ROOT%"
) else (
    if not exist "%PAPER_ROOT%\Paper_Alpaca_Trader.py" if not exist "%PAPER_ROOT%\Alpaca_Trader.py" (
        echo ERROR: Paper folder not found or missing Paper_Alpaca_Trader.py: %PAPER_ROOT%
        exit /b 1
    )
    cd /d "%PAPER_ROOT%"
)

if exist "%CD%\vm_env.cmd" call "%CD%\vm_env.cmd"
if not defined TRADING_ROOT set "TRADING_ROOT=C:\Users\devuk\OneDrive\Coding Projects\Trading"

set "GUARD_PY=%CD%\Scripts\trader_process_guard.py"
set "CAL_PY=%CD%\Scripts\is_us_trading_day.py"

if /I "%LANE%"=="status" goto :status
if /I "%LANE%"=="paper-reset" goto :paper_reset
if /I not "%LANE%"=="paper" if /I not "%LANE%"=="live" if /I not "%LANE%"=="p" if /I not "%LANE%"=="l" (
    if /I not "%LANE%"=="paper-reset" (
        echo ERROR: lane must be paper or live ^(got "%~1"^)
        exit /b 1
    )
)

if /I "%LANE%"=="p" set "LANE=paper"
if /I "%LANE%"=="l" set "LANE=live"

if /I "%LANE%"=="paper" goto :paper
if /I "%LANE%"=="paper-reset" goto :paper_reset
goto :live

:paper
set "TRADING_ENV=paper"
set "TRADING_SETTINGS_DIR=%TRADING_ROOT%\paper"
set "DASHBOARD_S3_KEY=data.json"
set "ALPACA_STRATEGY_OFFSET=98985.32"
set "SYMBOLS_WATCHLIST_PATH=%CD%\Config\symbols_watchlist_alpaca.json"
title PAPER - Strategy Trader
goto :run

:paper_reset
set "TRADING_ENV=paper"
set "TRADING_SETTINGS_DIR=%TRADING_ROOT%\paper"
set "DASHBOARD_S3_KEY=data.json"
set "PAPER_FRAMEWORK_RESET=1"
set "ALPACA_STRATEGY_OFFSET="
set "SYMBOLS_WATCHLIST_PATH=%CD%\Config\symbols_watchlist_alpaca.json"
title PAPER RESET - Strategy Trader
echo.
echo ===============================================================
echo  Paper framework reset — working balance will snap to $1,000
echo ===============================================================
echo.
goto :run

:live
set "TRADING_ENV=live"
set "TRADING_SETTINGS_DIR=%TRADING_ROOT%\live"
set "DASHBOARD_S3_KEY=live-data.json"
set "ALPACA_STRATEGY_OFFSET=0"
set "SYMBOLS_WATCHLIST_PATH=%CD%\Config\symbols_watchlist_alpaca.json"
title LIVE REAL MONEY - Strategy Trader
goto :run

:trading_day
REM Kept for reference; schedule path uses run_trader.cmd, not Start_trader.cmd.
if "%FORCE%"=="1" goto :run
py "%CAL_PY%" %TRADING_ENV%
if errorlevel 2 (
    echo Trader not started — not a US trading day.
    endlocal & exit /b 0
)
if errorlevel 1 (
    echo Calendar check failed — trader not started.
    endlocal & exit /b 1
)
goto :run

:status
set "STAT_LANE=%~2"
if /I "%STAT_LANE%"=="p" set "STAT_LANE=paper"
if /I "%STAT_LANE%"=="l" set "STAT_LANE=live"
if /I not "%STAT_LANE%"=="paper" if /I not "%STAT_LANE%"=="live" (
    echo Usage: Start_trader.cmd status paper ^| live
    exit /b 1
)
set "TRADING_ENV=%STAT_LANE%"
if /I "%STAT_LANE%"=="paper" set "TRADING_SETTINGS_DIR=%TRADING_ROOT%\paper"
if /I "%STAT_LANE%"=="live" set "TRADING_SETTINGS_DIR=%TRADING_ROOT%\live"
py "%GUARD_PY%" status %STAT_LANE%
exit /b %errorlevel%

:run
if "%FORCE%"=="1" set "TRADER_GUARD=force"
py "%CD%\Scripts\run_trader_locked.py"
set "EXIT_CODE=%errorlevel%"
endlocal & exit /b %EXIT_CODE%
