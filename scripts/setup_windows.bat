@echo off
cd /d "%~dp0.."
py -3.12 -m venv .venv
if errorlevel 1 goto failed
.venv\Scripts\python.exe -m pip install -r requirements.txt
if errorlevel 1 goto failed
echo Setup complete. Run scripts\run_windows.bat
exit /b 0
:failed
echo Setup failed. Install Python 3.12 64-bit with the Python launcher, then retry.
pause
exit /b 1
