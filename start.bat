@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo First start: setting up, about 2 minutes...
  py -3 -m venv .venv || python -m venv .venv
)
if not exist ".venv\Scripts\python.exe" (
  echo Python is missing. Install it from https://www.python.org/downloads/ and run this again.
  pause
  exit /b 1
)
echo Checking for video updates...
.venv\Scripts\python -m pip install -q --disable-pip-version-check --upgrade -r requirements.txt
.venv\Scripts\python -m grabdeck
pause
