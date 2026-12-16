@echo off
rem Creates .venv next to this file and installs the dependencies. Needs Python 3.10+ (py launcher).
cd /d "%~dp0"
py -3 -m venv .venv
if errorlevel 1 (
  echo Python 3 (py launcher) not found.
  pause
  exit /b 1
)
.venv\Scripts\python.exe -m pip install --upgrade pip
.venv\Scripts\python.exe -m pip install -r requirements.txt
echo Done. Start the app with run.bat
pause
