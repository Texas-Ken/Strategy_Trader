@echo off
REM Prefer worktree created by Live\setup_live_worktree.ps1 (full repo on branch live).
REM If this folder is not a worktree yet, run setup from Strategy_Trader first.
cd /d "%~dp0"
if not exist "Alpaca_Trader.py" (
  echo ERROR: Alpaca_Trader.py not found in %CD%
  echo Run: Strategy_Trader\Live\setup_live_worktree.ps1
  exit /b 1
)
set TRADING_ENV=live
set DASHBOARD_S3_KEY=live-data.json
set ALPACA_STRATEGY_OFFSET=0
title LIVE REAL MONEY - Strategy Trader
py Alpaca_Trader.py
