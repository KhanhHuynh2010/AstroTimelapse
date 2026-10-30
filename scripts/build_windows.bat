@echo off
cd /d "%~dp0.."
if not exist .venv\Scripts\python.exe (
    echo Run scripts\setup_windows.bat first.
    exit /b 1
)
.venv\Scripts\python.exe -m pip install pyinstaller
if errorlevel 1 exit /b 1
.venv\Scripts\python.exe -m PyInstaller --noconfirm --windowed --name AstroLapse main.py
exit /b %errorlevel%
