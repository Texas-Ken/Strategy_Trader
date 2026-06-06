@echo off
cd /d "%~dp0.."
py Scripts\vm_ops\build_vm_key_bundle.py
pause
