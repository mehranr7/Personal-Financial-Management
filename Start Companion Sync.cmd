@echo off
setlocal
call "%~dp0Start Ledgerly.cmd" -NoBrowser
if errorlevel 1 exit /b 1
cd /d "%~dp0backend"
".venv\Scripts\python.exe" -m app.companion
if errorlevel 1 pause
