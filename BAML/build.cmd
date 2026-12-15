@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    python -m venv .venv
    if errorlevel 1 goto fail
)
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check --only-binary=:all: -r requirements-build.txt
if errorlevel 1 goto fail
".venv\Scripts\python.exe" -B tools\release.py
if errorlevel 1 goto fail
echo Build completed.
exit /b 0
:fail
echo Build failed. See README.md.
pause
exit /b 1
