# Shared helpers for EchoMind's Windows scripts (dot-source this file). Windows PowerShell 5.1 compatible.
#
# Why the interpreter resolution exists: a Windows venv's Scripts\python.exe is a small launcher that
# starts the base interpreter named in pyvenv.cfg with __PYVENV_LAUNCHER__ pointing back at the venv.
# Some security products quarantine that launcher and then refuse to let it be re-created. The
# environment itself stays intact, so these helpers start the base interpreter the same way the
# launcher would, and verify sys.prefix before trusting it.

function Write-Step([string]$msg) { Write-Host "`n==> $msg" -ForegroundColor Cyan }
function Write-Warn([string]$msg) { Write-Host "    ! $msg" -ForegroundColor Yellow }
function Write-Ok([string]$msg) { Write-Host "    $msg" -ForegroundColor Green }

# Run a native program, stream stdout+stderr to the console (and the transcript) as plain text,
# and return its exit code. Native stderr is never turned into a PowerShell exception.
function Invoke-Logged([string]$Exe, [string[]]$Arguments) {
  $ErrorActionPreference = "Continue"
  # stderr lines arrive as ErrorRecords; print their text (PowerShell 5.1 shows the type name for blank ones)
  & $Exe @Arguments 2>&1 | ForEach-Object { if ($_ -is [System.Management.Automation.ErrorRecord]) { $_.Exception.Message } else { "$_" } } | Out-Host
  return $LASTEXITCODE
}

function Get-UvExe {
  $exe = (& python -c "import importlib.util; s = importlib.util.find_spec('uv'); print(__import__('uv').find_uv_bin() if s else '')")
  if (-not $exe -or -not (Test-Path $exe.Trim())) { throw "uv is not installed for the system Python. Run: python -m pip install --user uv" }
  return $exe.Trim()
}

function Get-VenvCfg([string]$VenvDir) {
  $cfg = Join-Path $VenvDir "pyvenv.cfg"
  $h = @{}
  if (Test-Path $cfg) {
    foreach ($line in Get-Content $cfg) { if ($line -match '^\s*([^=]+?)\s*=\s*(.*)$') { $h[$Matches[1].ToLower()] = $Matches[2].Trim() } }
  }
  return $h
}

# Returns @{ Exe; Launcher=$true|$false; EnvValue } or $null if the venv does not exist / has no usable interpreter.
function Resolve-VenvPython([string]$VenvDir) {
  $launcher = Join-Path $VenvDir "Scripts\python.exe"
  if (Test-Path $launcher) { return @{ Exe = $launcher; Launcher = $true; EnvValue = $null } }
  $cfg = Get-VenvCfg $VenvDir
  if (-not $cfg["home"]) { return $null }
  $base = Join-Path $cfg["home"] "python.exe"
  if (-not (Test-Path $base)) { return $null }
  return @{ Exe = $base; Launcher = $false; EnvValue = $launcher }
}

function Use-VenvEnv($vp) {
  # returns the previous value so the caller can restore it
  $old = $env:__PYVENV_LAUNCHER__
  if ($vp.Launcher) { Remove-Item Env:__PYVENV_LAUNCHER__ -ErrorAction SilentlyContinue } else { $env:__PYVENV_LAUNCHER__ = $vp.EnvValue }
  return $old
}
function Restore-VenvEnv($old) {
  if ($null -ne $old) { $env:__PYVENV_LAUNCHER__ = $old } else { Remove-Item Env:__PYVENV_LAUNCHER__ -ErrorAction SilentlyContinue }
}

# Run python inside the venv (works with or without the launcher). Returns the exit code.
function Invoke-VenvPython([string]$VenvDir, [string[]]$PyArgs) {
  $vp = Resolve-VenvPython $VenvDir
  if (-not $vp) { throw "No usable Python interpreter for $VenvDir" }
  $old = Use-VenvEnv $vp
  try { return (Invoke-Logged $vp.Exe $PyArgs) } finally { Restore-VenvEnv $old }
}

function Test-VenvPrefix([string]$VenvDir) {
  $vp = Resolve-VenvPython $VenvDir
  if (-not $vp) { return $false }
  $old = Use-VenvEnv $vp
  try { $prefix = (& $vp.Exe -c "import sys; print(sys.prefix)") } finally { Restore-VenvEnv $old }
  if (-not $prefix) { return $false }
  return ([IO.Path]::GetFullPath($prefix.Trim()).TrimEnd('\') -ieq [IO.Path]::GetFullPath($VenvDir).TrimEnd('\'))
}

# Create the venv if missing; if it exists but its launcher was removed, try to restore it; fall back
# to the base interpreter if Windows refuses (e.g. a security product blocks the file name).
function Initialize-Venv([string]$VenvDir, [string]$PythonVersion = "3.11") {
  $uv = Get-UvExe
  $name = Split-Path $VenvDir -Leaf
  $launcher = Join-Path $VenvDir "Scripts\python.exe"
  $cfgPath = Join-Path $VenvDir "pyvenv.cfg"
  if (Test-Path $launcher) {
    Write-Ok "${name}: environment present"
  } elseif (Test-Path $cfgPath) {
    Write-Warn "${name}: environment present but its python.exe launcher is missing - attempting to restore it"
    $ErrorActionPreference = "Continue"
    $uvOut = @(& $uv venv --allow-existing --python $PythonVersion $VenvDir 2>&1 | ForEach-Object { if ($_ -is [System.Management.Automation.ErrorRecord]) { $_.Exception.Message } else { "$_" } })
    $ErrorActionPreference = "Stop"
    if (Test-Path $launcher) { Write-Ok "launcher restored" }
    else {
      $cause = ($uvOut | Where-Object { $_ -match "denied|cause" } | Select-Object -Last 1)
      if ($cause) { Write-Warn ("restore failed: " + $cause.Trim()) }
      Write-Warn "Windows refused to re-create python.exe (typically a security product quarantining the venv launcher)."
      Write-Warn "Continuing with the base interpreter named in pyvenv.cfg. To restore the launcher, release it from your"
      Write-Warn "security software's quarantine or allow $VenvDir, then re-run this installer."
    }
  } else {
    Write-Ok "creating $name (Python $PythonVersion)"
    $null = Invoke-Logged $uv @("venv", "--python", $PythonVersion, $VenvDir)
    if (-not (Test-Path $cfgPath)) { throw "Could not create the virtual environment at $VenvDir" }
    if (-not (Test-Path $launcher)) { Write-Warn "venv created but python.exe could not be written; using the base interpreter fallback." }
  }
  if (-not (Test-VenvPrefix $VenvDir)) { throw "The interpreter for $VenvDir does not run inside that environment (sys.prefix check failed)." }
  Write-Ok "${name}: interpreter verified (sys.prefix = $VenvDir)"
}

# uv pip install into a venv, also when its launcher is missing. Returns uv's exit code.
function Install-IntoVenv([string]$VenvDir, [string[]]$UvArgs) {
  $uv = Get-UvExe
  $vp = Resolve-VenvPython $VenvDir
  if (-not $vp) { throw "No usable Python interpreter for $VenvDir" }
  if ($vp.Launcher) { return (Invoke-Logged $uv (@("pip", "install", "--python", $VenvDir) + $UvArgs)) }
  # Launcher missing: point uv at the base interpreter with __PYVENV_LAUNCHER__ set, so the interpreter
  # reports the venv as sys.prefix. --no-cache stops uv from reusing interpreter metadata cached for the
  # plain base interpreter (which would install into the wrong place).
  $old = Use-VenvEnv $vp
  try { return (Invoke-Logged $uv (@("pip", "install", "--no-cache", "--python", $vp.Exe) + $UvArgs)) } finally { Restore-VenvEnv $old }
}

# Write a copy of a requirements file without a UTF-8 BOM, optionally stripping +cu124 for CPU installs.
function Write-LocalRequirements([string]$Name, [bool]$Cuda) {
  if (-not (Test-Path $Name)) { return $null }
  $local = [IO.Path]::GetFileNameWithoutExtension($Name) + ".local.txt"
  $text = Get-Content $Name
  if (-not $Cuda) { $text = $text -replace '\+cu124', '' }
  [IO.File]::WriteAllLines((Join-Path (Get-Location) $local), [string[]]$text)
  return $local
}
