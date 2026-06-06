@echo off
setlocal EnableExtensions
REM PROC-001: Pre-market continuous verification (Task Scheduler weekdays 8:20 AM local)
REM   run_session_review.cmd
REM   run_session_review.cmd quick   -> faster gate (dashboard + trader P/L only)

cd /d "%~dp0"
set "LOG_DIR=%~dp0logs"
if not exist "%LOG_DIR%" mkdir "%LOG_DIR%"

for /f "tokens=2 delims==" %%i in ('"wmic os get localdatetime /value"') do set "datetime=%%i"
set "TODAY=%datetime:~0,4%-%datetime:~4,2%-%datetime:~6,2%"
set "LOG_FILE=%LOG_DIR%\session_review_%TODAY%.log"

set "QUICK_FLAG="
if /I "%~1"=="quick" set "QUICK_FLAG=--quick"

echo.
echo ===============================================================
echo  Strategy Trader - Session review (PROC-001)
echo  Date     : %TODAY%
echo  Time     : %time%
echo  Log file : %LOG_FILE%
echo ===============================================================
echo.

powershell -NoProfile -Command ^
  "& { py '%~dp0session_review.py' %QUICK_FLAG% 2>&1 | Tee-Object -FilePath '%LOG_FILE%' -Append }"
set "EXIT_CODE=%errorlevel%"
echo.
if %EXIT_CODE% NEQ 0 (
  echo SESSION REVIEW FAILED - do not rely on dashboard/trader until fixed.
) else (
  echo SESSION REVIEW PASSED - see refinements in log.
)
echo Exit code: %EXIT_CODE% at %time%
endlocal & exit /b %EXIT_CODE%
