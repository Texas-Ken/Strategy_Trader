@echo off
setlocal EnableExtensions
REM Run ONLY on the paper VM (RDP). Double-click or: Scripts\VM_SETUP_ONCE.bat
REM Expects repo at C:\StrategyTrader\Strategy_Trader

set "REPO=C:\StrategyTrader\Strategy_Trader"
set "PAPER=C:\StrategyTrader\Trading\paper"

if not exist "%REPO%\Alpaca_Trader.py" (
    echo ERROR: Repo not found at %REPO%
    echo Copy Strategy_Trader files there first.
    pause
    exit /b 1
)

mkdir "%PAPER%" 2>nul
cd /d "%REPO%"

echo Writing vm_env.cmd ...
(
echo @echo off
echo set TRADING_ROOT=C:\StrategyTrader\Trading
echo set ALPACA_STRATEGY_OFFSET=98985.32
echo set AWS_DEFAULT_REGION=us-east-1
echo set TRADING_CONFIG_KEY=PASTE_SAME_VALUE_AS_PC_USER_ENV
echo call C:\StrategyTrader\Trading\paper\aws_credentials.cmd
) > "%REPO%\vm_env.cmd"

if not exist "%PAPER%\aws_credentials.cmd" (
    echo Writing aws_credentials.cmd template ...
    (
    echo @echo off
    echo set AWS_ACCESS_KEY_ID=PASTE_KEY_HERE
    echo set AWS_SECRET_ACCESS_KEY=PASTE_SECRET_HERE
    ) > "%PAPER%\aws_credentials.cmd"
    echo.
    echo EDIT %PAPER%\aws_credentials.cmd with Sentinel keys, then run this bat again.
    notepad "%PAPER%\aws_credentials.cmd"
    pause
    exit /b 2
)

if not exist "%PAPER%\settings.enc" (
    echo.
    echo MISSING: %PAPER%\settings.enc
    echo Copy from PC: Trading\paper\settings.enc  to  %PAPER%\
    echo .env is NOT required - Start_trader.cmd + vm_env.cmd set the lane.
    pause
    exit /b 3
)

where py >nul 2>&1
if errorlevel 1 (
    echo Installing Python 3.11 ...
    winget install -e --id Python.Python.3.11 --accept-package-agreements --accept-source-agreements
)

cd /d "%REPO%"
py -m pip install -r requirements.txt
if errorlevel 1 (
    echo pip install failed.
    pause
    exit /b 4
)

py Scripts\is_us_trading_day.py paper
echo.
echo If settings.enc and aws keys are OK, run: py session_review.py
echo Do NOT Start_trader until desktop paper is stopped.
pause
