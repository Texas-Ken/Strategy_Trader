@echo off
cd /d "%~dp0"
py "%~dp0seed_vm_keys.py"
exit /b %ERRORLEVEL%
