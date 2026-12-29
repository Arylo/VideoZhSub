@echo off
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0select_plan.ps1" %*
exit /b %ERRORLEVEL%
