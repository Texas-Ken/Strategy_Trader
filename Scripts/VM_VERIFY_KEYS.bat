@echo off
setlocal EnableExtensions
set "REPO=C:\StrategyTrader\Strategy_Trader"
set "PAPER=C:\StrategyTrader\Trading\paper"

if not exist "%REPO%\Alpaca_Trader.py" (
    echo ERROR: Repo not found at %REPO%
    exit /b 1
)

cd /d "%REPO%"
if exist "%REPO%\vm_env.cmd" call "%REPO%\vm_env.cmd"
if not defined TRADING_ROOT set "TRADING_ROOT=C:\StrategyTrader\Trading"
if not defined TRADING_SETTINGS_DIR set "TRADING_SETTINGS_DIR=%PAPER%"
if exist "%PAPER%\aws_credentials.cmd" call "%PAPER%\aws_credentials.cmd"

echo.
echo === VM KEY VERIFY ===
echo.

where py >nul 2>&1
if errorlevel 1 (
    echo FAIL: Python not found
    exit /b 1
)

py "%REPO%\Scripts\vm_verify_keys.py"
exit /b %ERRORLEVEL%
