@echo off
cd /d "%~dp0"
".venv\Scripts\python.exe" -I offline\run.py %*
if errorlevel 1 pause
