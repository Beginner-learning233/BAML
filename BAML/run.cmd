@echo off
setlocal
cd /d "%~dp0"
".venv\Scripts\python.exe" -B main.py %*
set "result=%errorlevel%"
if not "%result%"=="0" if "%~1"=="" pause
exit /b %result%
