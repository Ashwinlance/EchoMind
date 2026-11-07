@echo off
rem EchoMind one-click start: starts the backend and web UI in the background, then opens the browser.
rem Double-click this file, or the "EchoMind" desktop shortcut (created by scripts\create-shortcuts.ps1).
title EchoMind
"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -ExecutionPolicy Bypass -File "%~dp0start.ps1" %*
if errorlevel 1 (
  echo.
  echo   Press any key to close this window.
  pause >nul
  exit /b 1
)
