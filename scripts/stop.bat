@echo off
rem Stops EchoMind's backend and web UI (only EchoMind's own processes). Used by the "Stop EchoMind" shortcut.
title Stop EchoMind
"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -ExecutionPolicy Bypass -File "%~dp0stop.ps1" %*
if errorlevel 1 (
  echo.
  echo   Press any key to close this window.
  pause >nul
  exit /b 1
)
