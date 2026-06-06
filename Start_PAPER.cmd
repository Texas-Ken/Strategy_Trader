@echo off
setlocal EnableExtensions
REM Desktop / VM shortcut entry — Paper_Alpaca_Trader (N+1).
cd /d "%~dp0"
if exist "%~dp0vm_env.cmd" call "%~dp0vm_env.cmd"
color 0A
title PAPER - Strategy Trader
call "%~dp0Start_trader.cmd" paper
exit /b %ERRORLEVEL%
