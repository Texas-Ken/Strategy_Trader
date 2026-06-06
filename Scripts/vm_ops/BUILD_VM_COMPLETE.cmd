@echo off
cd /d "%~dp0..\.."
py Scripts\vm_ops\build_vm_complete_zip.py
if errorlevel 1 pause
else explorer Temp
exit /b %ERRORLEVEL%
