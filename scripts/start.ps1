<#
.SYNOPSIS
  Starts EchoMind (API + built web UI) on http://127.0.0.1:8765 and opens the browser.
.PARAMETER NoBrowser
  Do not open the browser.
.PARAMETER Port
  Port to listen on (default 8765).
#>
param([switch]$NoBrowser, [int]$Port = 8765)
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
. (Join-Path $PSScriptRoot "_common.ps1")
$Venv = Join-Path $Root "backend\.venv"
$vp = Resolve-VenvPython $Venv
if (-not $vp) { throw "EchoMind is not installed yet. Run scripts\install.ps1 first." }
if (-not $vp.Launcher) {
  Write-Warn "backend\.venv\Scripts\python.exe is missing (security software?) - starting through the base interpreter instead."
}
if (-not (Test-Path (Join-Path $Root "frontend\dist\index.html"))) {
  Write-Host "Web UI not built - building now..." -ForegroundColor Yellow
  Push-Location (Join-Path $Root "frontend"); npm run build; Pop-Location
}
$env:ECHOMIND_PORT = "$Port"
$url = "http://127.0.0.1:$Port"
if (-not $NoBrowser) {
  Start-Job -ScriptBlock {
    param($u)
    for ($i = 0; $i -lt 120; $i++) {
      try { Invoke-WebRequest "$u/api/health" -UseBasicParsing -TimeoutSec 2 | Out-Null; Start-Process $u; return } catch { Start-Sleep -Milliseconds 500 }
    }
  } -ArgumentList $url | Out-Null
}
Write-Host "EchoMind is starting on $url  (Ctrl+C to stop)" -ForegroundColor Green
Push-Location (Join-Path $Root "backend")
$old = Use-VenvEnv $vp
try { & $vp.Exe -m echomind.cli serve } finally { Restore-VenvEnv $old; Pop-Location }
