<#
.SYNOPSIS
  Stops EchoMind: its backend and its web UI.
.DESCRIPTION
  Stops only EchoMind's own processes:
   * the servers that scripts\start.ps1 recorded (same process id, start time and program),
   * an EchoMind backend started another way: a python process running "echomind.cli serve" with this
     project's backend\.venv loaded,
   * an EchoMind web UI started another way: Vite running from this project's frontend folder,
  together with their child processes (FFmpeg, the sound-effects worker, esbuild). Unrelated Python and
  Node processes are never touched. A job that was still running is marked as failed the next time
  EchoMind starts, and you can run it again.
.PARAMETER Port
  Backend port to check when the launcher has no record of one. Default 8765.
.PARAMETER FromShortcut
  Set by the desktop shortcut: the window stays open for a few seconds.
#>
param([int]$Port = 8765, [switch]$FromShortcut)
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
. (Join-Path $PSScriptRoot "_common.ps1")
. (Join-Path $PSScriptRoot "_launcher.ps1")

$paths = Get-LauncherPaths $Root
Start-LauncherLog $paths "stop"
Write-Host ""
Write-Line "  Stopping EchoMind" Cyan
Write-Line "  project  $Root"

$lock = $null
$exitCode = 0
try {
  $lock = Enter-LauncherLock $Root
  $state = Read-LauncherState $paths.State
  $recBackend = $null
  $recUi = $null
  if ($state) {
    $recBackend = Get-RecordedProcess $state.backend
    $recUi = Get-RecordedProcess $state.ui
    if ($state.backend -and $state.backend.port -and -not $PSBoundParameters.ContainsKey("Port")) { $Port = [int]$state.backend.port }
  }

  $targets = New-Object System.Collections.ArrayList
  if ($recBackend) { [void]$targets.Add(@{ Id = $recBackend.Id; Label = "backend" }) }
  foreach ($b in Find-ProjectBackends $Root) {
    if ($recBackend -and [int]$b.ProcessId -eq $recBackend.Id) { continue }
    [void]$targets.Add(@{ Id = [int]$b.ProcessId; Label = "backend (started outside the launcher)" })
  }
  if ($recUi) { [void]$targets.Add(@{ Id = $recUi.Id; Label = "web UI" }) }
  foreach ($n in Find-ProjectWebUi $Root) {
    if ($recUi -and [int]$n.ProcessId -eq $recUi.Id) { continue }
    [void]$targets.Add(@{ Id = [int]$n.ProcessId; Label = "web UI (started outside the launcher)" })
  }

  if ($targets.Count -eq 0) {
    Write-Line "  EchoMind is not running." Green
  } else {
    $problems = @()
    foreach ($t in $targets) {
      $r = Stop-EchoMindTree $t.Id
      if ($r.Failed.Count -gt 0) {
        $problems += $r.Failed
        Write-Line ("  FAILED   {0} (PID {1})" -f $t.Label, $t.Id) Red
      } else {
        $children = [Math]::Max(0, $r.Stopped - 1)
        $extra = ""
        if ($children -eq 1) { $extra = " and 1 child process" } elseif ($children -gt 1) { $extra = " and $children child processes" }
        Write-Line ("  stopped  {0} (PID {1}){2}" -f $t.Label, $t.Id, $extra) Green
      }
    }
    if ($problems.Count -gt 0) {
      throw ("Some EchoMind processes could not be stopped:`n    " + ($problems -join "`n    "))
    }
    Write-Line "  EchoMind is stopped." Green
  }
  Save-LauncherState $paths.State $Root $null $null   # forget the stopped processes

  if (Get-EchoMindHealth "http://127.0.0.1:$Port") {
    Write-Line "  note     an EchoMind backend still answers on port $Port, but it does not run from this folder, so it was left running." Yellow
  }
} catch {
  $exitCode = 1
  Write-Line ("  " + $_.Exception.Message) Red
  Write-Line "  launcher log: $($paths.LauncherLog)"
} finally {
  Exit-LauncherLock $lock
}
if ($exitCode -eq 0 -and $FromShortcut) { Start-Sleep -Seconds 3 }
exit $exitCode
