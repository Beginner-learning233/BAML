@echo off
setlocal
cd /d "%~dp0"
".venv\Scripts\python.exe" -I -B bami_player.py
if errorlevel 1 pause
