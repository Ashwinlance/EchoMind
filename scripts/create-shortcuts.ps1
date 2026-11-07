<#
.SYNOPSIS
  Creates the "EchoMind" and "Stop EchoMind" shortcuts on your desktop. Can also start EchoMind when you
  sign in to Windows, but only if you ask for it with -EnableStartup.
.DESCRIPTION
  The shortcuts point at this EchoMind folder, wherever it is; run this again if you move the folder.
  "EchoMind" runs scripts\start.bat: it starts EchoMind if needed and opens it in your browser.
  "Stop EchoMind" runs scripts\stop.bat. Both can be pinned to the taskbar or the Start menu.
.PARAMETER EnableStartup
  Also start EchoMind in the background when you sign in to Windows (no browser window; the desktop
  shortcut then opens EchoMind instantly).
.PARAMETER DisableStartup
  Stop starting EchoMind when you sign in.
.PARAMETER Remove
  Remove the desktop shortcuts and the sign-in entry.
#>
param([switch]$EnableStartup, [switch]$DisableStartup, [switch]$Remove)
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$Scripts = Join-Path $Root "scripts"
$Desktop = [Environment]::GetFolderPath("Desktop")        # follows OneDrive / redirected desktops
$StartupDir = [Environment]::GetFolderPath("Startup")
$Cmd = Join-Path $env:SystemRoot "System32\cmd.exe"
$Shell = New-Object -ComObject WScript.Shell

$StartLnk = Join-Path $Desktop "EchoMind.lnk"
$StopLnk = Join-Path $Desktop "Stop EchoMind.lnk"
$SignInLnk = Join-Path $StartupDir "EchoMind.lnk"

# True if an existing shortcut runs one of THIS folder's scripts (other shortcuts are never removed).
function Test-OurShortcut([string]$Path) {
  if (-not (Test-Path $Path)) { return $false }
  $l = $Shell.CreateShortcut($Path)
  return ("$($l.TargetPath) $($l.Arguments)").ToLowerInvariant().Contains($Scripts.ToLowerInvariant() + "\")
}

function New-EchoMindShortcut([string]$Path, [string]$Script, [string]$ScriptArgs, [string]$Icon, [string]$Description, [int]$WindowStyle) {
  $target = Join-Path $Scripts $Script
  if (-not (Test-Path $target)) { throw "Missing $target" }
  if ((Test-Path $Path) -and -not (Test-OurShortcut $Path)) {
    $old = $Shell.CreateShortcut($Path)
    Write-Host "  replacing $Path (it pointed to $($old.TargetPath) $($old.Arguments))" -ForegroundColor Yellow
  }
  $l = $Shell.CreateShortcut($Path)
  # cmd.exe as the target (rather than the .bat itself) lets Windows pin the shortcut to the taskbar.
  $l.TargetPath = $Cmd
  $l.Arguments = '/c ""{0}" {1}"' -f $target, $ScriptArgs
  $l.WorkingDirectory = $Root
  $iconPath = Join-Path $Scripts $Icon
  if (Test-Path $iconPath) { $l.IconLocation = "$iconPath,0" }
  else { Write-Host "  note     $iconPath not found; using the default icon" -ForegroundColor Yellow }
  $l.Description = $Description
  $l.WindowStyle = $WindowStyle   # 1 = normal window, 7 = minimized
  $l.Save()
  $check = $Shell.CreateShortcut($Path)
  if ($check.TargetPath -ine $Cmd -or $check.WorkingDirectory -ine $Root -or -not $check.Arguments.Contains($target)) {
    throw "The shortcut $Path was not saved correctly."
  }
  Write-Host "  created  $Path" -ForegroundColor Green
}

function Remove-EchoMindShortcut([string]$Path) {
  if (-not (Test-Path $Path)) { return }
  if (Test-OurShortcut $Path) {
    Remove-Item $Path -Force
    Write-Host "  removed  $Path" -ForegroundColor Green
  } else {
    Write-Host "  kept     $Path (it does not belong to this EchoMind folder)" -ForegroundColor Yellow
  }
}

Write-Host ""
Write-Host "  EchoMind shortcuts" -ForegroundColor Cyan
Write-Host "  project  $Root"
if ($Remove) {
  Remove-EchoMindShortcut $StartLnk
  Remove-EchoMindShortcut $StopLnk
  Remove-EchoMindShortcut $SignInLnk
  exit 0
}

New-EchoMindShortcut $StartLnk "start.bat" "-FromShortcut" "echomind.ico" "Start EchoMind and open it in your browser" 1
New-EchoMindShortcut $StopLnk "stop.bat" "-FromShortcut" "echomind-stop.ico" "Stop EchoMind (only EchoMind's own processes)" 1

if ($EnableStartup) {
  New-EchoMindShortcut $SignInLnk "start.bat" "-NoBrowser" "echomind.ico" "Start EchoMind in the background when you sign in" 7
  Write-Host "  start at sign-in: on (EchoMind starts in the background; undo with -DisableStartup)" -ForegroundColor Green
} elseif ($DisableStartup) {
  if (Test-Path $SignInLnk) { Remove-EchoMindShortcut $SignInLnk }
  Write-Host "  start at sign-in: off"
} elseif (Test-OurShortcut $SignInLnk) {
  Write-Host "  start at sign-in: on (turn off: scripts\create-shortcuts.ps1 -DisableStartup)"
} else {
  Write-Host "  start at sign-in: off (turn on: scripts\create-shortcuts.ps1 -EnableStartup)"
}
exit 0
