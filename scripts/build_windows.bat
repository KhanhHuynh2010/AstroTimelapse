@echo off
setlocal
cd /d "%~dp0.."
if exist .venv\Scripts\python.exe (
    set "ASTROLAPSE_BUILD_PYTHON=.venv\Scripts\python.exe"
) else if exist .runtime\python\python.exe (
    set "ASTROLAPSE_BUILD_PYTHON=.runtime\python\python.exe"
) else (
    echo Run scripts\setup_windows.bat first, then install requirements-build.txt.
    exit /b 1
)
"%ASTROLAPSE_BUILD_PYTHON%" scripts\build_windows.py %*
exit /b %errorlevel%
