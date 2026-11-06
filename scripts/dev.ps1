<#
.SYNOPSIS
  Development mode: backend on :8765 and the Vite dev server on http://127.0.0.1:5173 (hot reload).
  Press Ctrl+C to stop both.
#>
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
. (Join-Path $PSScriptRoot "_common.ps1")
$vp = Resolve-VenvPython (Join-Path $Root "backend\.venv")
if (-not $vp) { throw "EchoMind is not installed yet. Run scripts\install.ps1 first." }
if (-not $vp.Launcher) { Write-Warn "backend\.venv\Scripts\python.exe is missing (security software?) - using the base interpreter." }
# The child inherits __PYVENV_LAUNCHER__ when the launcher is missing.
$old = Use-VenvEnv $vp
try {
  # No --reload: the reloader spawns a child process that would be orphaned when this script stops it.
  $backend = Start-Process -PassThru -NoNewWindow -WorkingDirectory (Join-Path $Root "backend") -FilePath $vp.Exe `
    -ArgumentList "-m", "echomind.cli", "serve"
} finally { Restore-VenvEnv $old }
try {
  Push-Location (Join-Path $Root "frontend")
  npx vite --strictPort
} finally {
  Pop-Location
  if (-not $backend.HasExited) { Stop-Process -Id $backend.Id -Force }
}
