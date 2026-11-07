<#
.SYNOPSIS
  Starts EchoMind in the background and opens it in your default browser.
.DESCRIPTION
  1. Checks the Python environments and the web UI's packages. Nothing is installed or downloaded.
  2. Starts the backend (API, http://127.0.0.1:8765) and the web UI (Vite, http://127.0.0.1:8766) as
     background processes without windows. They keep running after this window closes.
  3. Waits until both answer, including a request from the web UI through to the backend.
  4. Opens the web UI in your default browser.
  If EchoMind is already running, it only opens the browser. Stop EchoMind with scripts\stop.bat or the
  "Stop EchoMind" desktop shortcut. Logs: data\logs\launcher.log, backend.*.log and webui.*.log.
.PARAMETER NoBrowser
  Start (or check) EchoMind without opening the browser.
.PARAMETER Port
  Backend (API) port. Default 8765.
.PARAMETER UiPort
  Web UI port. Default 8766.
.PARAMETER FromShortcut
  Set by the desktop shortcut: after a successful start the window stays open for a few seconds.
#>
param([switch]$NoBrowser, [int]$Port = 8765, [int]$UiPort = 8766, [switch]$FromShortcut)
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
. (Join-Path $PSScriptRoot "_common.ps1")
. (Join-Path $PSScriptRoot "_launcher.ps1")

$paths = Get-LauncherPaths $Root
Start-LauncherLog $paths ("start " + (($PSBoundParameters.Keys | ForEach-Object { "-$_" }) -join " "))

function Assert-BackendReady {
  $venv = Join-Path $Root "backend\.venv"
  $vp = Resolve-VenvPython $venv
  if (-not $vp) {
    throw "EchoMind's Python environment (backend\.venv) was not found. Install EchoMind first: powershell -ExecutionPolicy Bypass -File scripts\install.ps1"
  }
  if (-not $vp.Launcher) {
    Write-Line "  note     backend\.venv\Scripts\python.exe is missing (security software?); using the base interpreter named in pyvenv.cfg" Yellow
  }
  $old = Use-VenvEnv $vp
  try { $r = Invoke-Capture $vp.Exe @("-c", "import sys, fastapi, uvicorn; print(sys.prefix)") } finally { Restore-VenvEnv $old }
  if ($r.Code -ne 0) {
    throw ("EchoMind's Python environment is incomplete:`n    " + ($r.Output -join "`n    ") +
      "`n  Repair it with: powershell -ExecutionPolicy Bypass -File scripts\install.ps1 -Only main,verify")
  }
  $prefix = [string]($r.Output | Select-Object -Last 1)
  $have = ""
  try { $have = [IO.Path]::GetFullPath($prefix.Trim()).TrimEnd('\') } catch { }
  if ($have -ine [IO.Path]::GetFullPath($venv).TrimEnd('\')) {
    throw "The interpreter for backend\.venv does not run inside that environment (sys.prefix = $prefix). Repair it with: powershell -ExecutionPolicy Bypass -File scripts\install.ps1 -Only main,verify"
  }
  Write-Line "  ok       Python environment (backend\.venv)" Green
  if (Test-Path (Join-Path $Root "backend\.venv-aux\pyvenv.cfg")) {
    Write-Line "  ok       auxiliary environment (backend\.venv-aux)" Green
  } else {
    Write-Line "  note     backend\.venv-aux is missing: Sound Effects and Voice Design need it (scripts\install.ps1 -Only aux)" Yellow
  }
  return $vp
}

function Assert-WebUiReady {
  $node = Get-Command node.exe -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
  if (-not $node) {
    throw "Node.js was not found. Install Node.js 20 or newer from https://nodejs.org, then start EchoMind again."
  }
  $ver = [string]((Invoke-Capture $node.Source @("--version")).Output | Select-Object -First 1)
  if ($ver -match '^v(\d+)\.' -and [int]$Matches[1] -lt 20) {
    throw "Node.js $ver is too old for the web UI. Install Node.js 20 or newer from https://nodejs.org."
  }
  $vite = Join-Path $Root "frontend\node_modules\vite\bin\vite.js"
  if (-not (Test-Path $vite)) {
    throw "The web UI's packages are not installed (frontend\node_modules). Install them with: powershell -ExecutionPolicy Bypass -File scripts\install.ps1 -Only frontend"
  }
  $marker = Join-Path $Root "frontend\node_modules\.echomind-lock.sha256"
  $lockFile = Join-Path $Root "frontend\package-lock.json"
  if ((Test-Path $marker) -and (Test-Path $lockFile)) {
    if ((Get-Content $marker -Raw).Trim() -ne (Get-FileHash $lockFile -Algorithm SHA256).Hash) {
      Write-Line "  note     the web UI's packages are older than package-lock.json; update them with scripts\install.ps1 -Only frontend" Yellow
    }
  }
  Write-Line "  ok       Node.js $ver and the web UI's packages" Green
  return @{ Node = $node.Source; Vite = $vite }
}

function Start-Backend($Vp) {
  $out = Initialize-LogFile $paths.BackendOut
  $err = Initialize-LogFile $paths.BackendErr
  $saved = @{}
  foreach ($k in @("ECHOMIND_PORT", "PYTHONUNBUFFERED")) { $saved[$k] = [Environment]::GetEnvironmentVariable($k, "Process") }
  $env:ECHOMIND_PORT = "$Port"
  $env:PYTHONUNBUFFERED = "1"
  $old = Use-VenvEnv $Vp
  try {
    # Hidden window = its own (invisible) console, so closing this window does not stop the server.
    $p = Start-Process -FilePath $Vp.Exe -ArgumentList "-m echomind.cli serve" -WorkingDirectory (Join-Path $Root "backend") `
      -WindowStyle Hidden -RedirectStandardOutput $out -RedirectStandardError $err -PassThru
  } finally {
    Restore-VenvEnv $old
    foreach ($k in $saved.Keys) { [Environment]::SetEnvironmentVariable($k, $saved[$k], "Process") }
  }
  $null = $p.Handle   # keeps the exit code readable if it stops during startup
  Write-LauncherLog ("backend process {0}: {1} -m echomind.cli serve (logs: {2})" -f $p.Id, $Vp.Exe, $out)
  return @{ Process = $p; Out = $out; Err = $err }
}

function Start-WebUi($Ui) {
  $out = Initialize-LogFile $paths.UiOut
  $err = Initialize-LogFile $paths.UiErr
  $saved = [Environment]::GetEnvironmentVariable("ECHOMIND_BACKEND", "Process")
  $env:ECHOMIND_BACKEND = "http://127.0.0.1:$Port"   # the Vite proxy forwards /api/, /ws and /docs here
  try {
    $p = Start-Process -FilePath $Ui.Node -ArgumentList ('"{0}" --host 127.0.0.1 --port {1} --strictPort' -f $Ui.Vite, $UiPort) `
      -WorkingDirectory (Join-Path $Root "frontend") -WindowStyle Hidden -RedirectStandardOutput $out -RedirectStandardError $err -PassThru
  } finally { [Environment]::SetEnvironmentVariable("ECHOMIND_BACKEND", $saved, "Process") }
  $null = $p.Handle
  Write-LauncherLog ("web UI process {0}: node vite --port {1} (logs: {2})" -f $p.Id, $UiPort, $out)
  return @{ Process = $p; Out = $out; Err = $err }
}

Write-Host ""
Write-Line "  EchoMind" Cyan
Write-Line "  project  $Root"

$lock = $null
$started = @()          # processes started by this attempt; stopped again if the start fails
$backendEntry = $null   # what data\run\launcher.json records
$uiEntry = $null
$exitCode = 0
try {
  $lock = Enter-LauncherLock $Root

  # ---- what is already running?
  $state = Read-LauncherState $paths.State
  $recBackend = $null
  $recUi = $null
  if ($state) {
    $recBackend = Get-RecordedProcess $state.backend
    $recUi = Get-RecordedProcess $state.ui
  }
  if ($recBackend) {   # a running instance keeps its ports
    $backendEntry = $state.backend
    if ($PSBoundParameters.ContainsKey("Port") -and [int]$state.backend.port -ne $Port) {
      Write-Line "  note     EchoMind already runs its backend on port $($state.backend.port); stop EchoMind first to change it." Yellow
    }
    $Port = [int]$state.backend.port
  }
  if ($recUi) {
    $uiEntry = $state.ui
    if ($PSBoundParameters.ContainsKey("UiPort") -and [int]$state.ui.port -ne $UiPort) {
      Write-Line "  note     EchoMind already runs its web UI on port $($state.ui.port); stop EchoMind first to change it." Yellow
    }
    $UiPort = [int]$state.ui.port
  }
  $backendUrl = "http://127.0.0.1:$Port"
  $uiUrl = "http://127.0.0.1:$UiPort"

  # ---- checks first, so nothing is started when something is missing
  $backendWait = $null; $backendLogs = @($paths.BackendErr, $paths.BackendOut); $vp = $null
  $version = Get-EchoMindHealth $backendUrl
  if ($version) {
    Write-Line "  running  backend   $backendUrl (EchoMind $version)" Green
  } elseif ($recBackend) {
    Write-Line "  note     the backend (PID $($recBackend.Id)) is running but not answering yet" Yellow
    $backendWait = $recBackend
  } else {
    if (-not (Test-PortFree $Port)) {
      throw "Port $Port (EchoMind's backend) is already used by $(Get-PortOwnerText $Port). Close that program, or start EchoMind on another port: scripts\start.bat -Port <number>"
    }
    $vp = Assert-BackendReady
  }

  $uiWait = $null; $uiLogs = @($paths.UiErr, $paths.UiOut); $ui = $null
  if (Test-WebUi $uiUrl) {
    Write-Line "  running  web UI    $uiUrl" Green
  } elseif ($recUi) {
    Write-Line "  note     the web UI (PID $($recUi.Id)) is running but not answering yet" Yellow
    $uiWait = $recUi
  } else {
    if (-not (Test-PortFree $UiPort)) {
      throw "Port $UiPort (EchoMind's web UI) is already used by $(Get-PortOwnerText $UiPort). Close that program, or use another port: scripts\start.bat -UiPort <number>"
    }
    $ui = Assert-WebUiReady
  }

  # ---- start what is missing (recorded immediately, so stop.ps1 can always find it)
  if ($vp) {
    Write-Line "  starting backend   $backendUrl"
    $b = Start-Backend $vp
    $started += $b.Process
    $backendWait = $b.Process
    $backendLogs = @($b.Err, $b.Out)
    $backendEntry = New-ProcessEntry $b.Process $Port
    Save-LauncherState $paths.State $Root $backendEntry $uiEntry
  }
  if ($ui) {
    Write-Line "  starting web UI    $uiUrl"
    $u = Start-WebUi $ui
    $started += $u.Process
    $uiWait = $u.Process
    $uiLogs = @($u.Err, $u.Out)
    $uiEntry = New-ProcessEntry $u.Process $UiPort
    Save-LauncherState $paths.State $Root $backendEntry $uiEntry
  }

  # ---- wait until they answer
  if ($backendWait) {
    if (-not (Wait-ForService { Get-EchoMindHealth $backendUrl } $backendWait 180 "backend")) {
      foreach ($f in $backendLogs) { Show-LogTail $f 30 }
      throw "The backend did not start. Its log is above; full logs are in $($paths.Logs)"
    }
  }
  if ($uiWait) {
    if (-not (Wait-ForService { Test-WebUi $uiUrl } $uiWait 90 "web UI")) {
      foreach ($f in $uiLogs) { Show-LogTail $f 30 }
      throw "The web UI did not start. Its log is above; full logs are in $($paths.Logs)"
    }
  }
  if (-not (Get-EchoMindHealth $uiUrl)) {
    throw "The web UI at $uiUrl cannot reach the backend at $backendUrl. Stop EchoMind and start it again."
  }
  Write-Line "  ok       web UI -> backend connection" Green

  # ---- open it
  Write-Host ""
  if ($started.Count -eq 0) { Write-Line "  EchoMind was already running." Green } else { Write-Line "  EchoMind is running." Green }
  Write-Line "    web UI   $uiUrl"
  Write-Line "    API      $backendUrl   (API docs: $backendUrl/docs)"
  Write-Line "    logs     $($paths.Logs)"
  Write-Line "    stop     the ""Stop EchoMind"" desktop shortcut, or scripts\stop.bat"
  if ($NoBrowser) {
    Write-Line "  browser  not opened (-NoBrowser)"
  } else {
    Write-Line "  opening  $uiUrl in your default browser"
    Start-Process $uiUrl
  }
} catch {
  $exitCode = 1
  Write-Host ""
  Write-Line ("  EchoMind could not start: " + $_.Exception.Message) Red
  if ($started.Count -gt 0) {
    Write-Line "  stopping the processes this attempt started..." Yellow
    foreach ($p in $started) { $null = Stop-EchoMindTree $p.Id }
    if ($backendEntry -and ($started | Where-Object { $_.Id -eq [int]$backendEntry.pid })) { $backendEntry = $null }
    if ($uiEntry -and ($started | Where-Object { $_.Id -eq [int]$uiEntry.pid })) { $uiEntry = $null }
    Save-LauncherState $paths.State $Root $backendEntry $uiEntry
  }
  Write-Line "  launcher log: $($paths.LauncherLog)"
} finally {
  Exit-LauncherLock $lock
}
if ($exitCode -eq 0 -and $FromShortcut) {
  Write-Host ""
  Write-Host "  This window closes in 5 seconds."
  Start-Sleep -Seconds 5
}
exit $exitCode
