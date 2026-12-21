@echo off
setlocal
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0start-lims-windows.ps1" %*
if errorlevel 1 (
  echo LIMS launcher failed. Review the message above.
  pause
  exit /b 1
)
echo LIMS launcher completed.
pause
