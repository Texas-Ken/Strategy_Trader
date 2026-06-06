@echo off
cd /d "%~dp0"
powershell -ExecutionPolicy Bypass -File "%~dp0Scripts\safe_promote_to_live.ps1" %*
