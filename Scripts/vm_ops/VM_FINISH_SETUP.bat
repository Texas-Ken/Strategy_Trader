@echo off
cd /d C:\StrategyTrader\Setup
py vm_finish_setup.py %*
if errorlevel 1 pause
exit /b %ERRORLEVEL%
