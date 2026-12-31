@echo off
setlocal
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0Start-Ledgerly.ps1" -Stop %*
set "launcher_status=%errorlevel%"
if not "%launcher_status%"=="0" pause
exit /b %launcher_status%
