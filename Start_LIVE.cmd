@echo off
setlocal EnableExtensions
REM Desktop shortcut — Alpaca LIVE (real money).
cd /d "%~dp0"
color 4F
title LIVE REAL MONEY - Strategy Trader
call "%~dp0Start_trader.cmd" live
exit /b %ERRORLEVEL%
