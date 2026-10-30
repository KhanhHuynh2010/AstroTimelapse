@echo off
cd /d "%~dp0.."
if exist .venv\Scripts\python.exe (
    .venv\Scripts\python.exe main.py
) else if exist .runtime\python\python.exe (
    .runtime\python\python.exe main.py
) else (
    echo Run scripts\setup_windows.bat first.
    pause
    exit /b 1
)
