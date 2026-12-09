@echo off
rem Starts guitartab and opens it in your browser. Close this window to quit.
cd /d "%~dp0"
title guitartab - close this window to quit
if not exist ".venv\Scripts\python.exe" (
  echo guitartab isn't set up yet. Double-click Setup.cmd first.
  pause & exit /b 1
)
".venv\Scripts\python.exe" app.py
if errorlevel 1 pause
