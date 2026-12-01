@echo off
rem Starts Magnitude sensitivity on this computer and opens it in the browser.
cd /d "%~dp0"
if not exist "magsens_venv\Scripts\python.exe" (
  echo First-time setup: creating the Python environment...
  py -3 -m venv magsens_venv || goto :failed
  magsens_venv\Scripts\python -m pip install --no-cache-dir -r requirements.txt || goto :failed
  magsens_venv\Scripts\python -m pip install --no-cache-dir --no-deps -e . || goto :failed
)
magsens_venv\Scripts\python -m magnitude_sensitivity %*
goto :eof

:failed
echo Setup failed. Python 3.12 or newer is needed: https://www.python.org/downloads/
pause
