@echo off
rem Start AstroLapse with a console window that shows error messages.
title AstroLapse (debug)
"%~dp0python\python.exe" "%~dp0main.py"
echo.
echo AstroLapse exited with code %errorlevel%. Copy the messages above when reporting a problem.
pause
