<#
.SYNOPSIS
  Installs or repairs EchoMind on Windows. Safe to re-run: existing environments are reused,
  satisfied packages are not reinstalled, and node_modules is only reinstalled when package-lock.json changes.

.PARAMETER Cpu
  Install CPU-only PyTorch (no NVIDIA GPU).
.PARAMETER SkipModels
  Do not download model weights now (they download on first use instead).
.PARAMETER PullLlm
  Also run `ollama pull gemma3:4b` for dubbing translation and voice agents.
.PARAMETER VoiceDesign
  Also install the optional Voice Design engine (Parler-TTS 0.2.3 from PyPI) and its model (~3.5 GB).
.PARAMETER Only
  Install only some components: main, aux, voice-design, frontend, models, verify (comma separated).
  Default: main, aux, frontend, models, verify (+ voice-design with -VoiceDesign).

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File scripts\install.ps1
.EXAMPLE
  powershell -ExecutionPolicy Bypass -File scripts\install.ps1 -Only aux,verify          # repair the auxiliary environment
.EXAMPLE
  powershell -ExecutionPolicy Bypass -File scripts\install.ps1 -Only voice-design,verify  # add Voice Design later
#>
param(
  [switch]$Cpu, [switch]$SkipModels, [switch]$PullLlm, [switch]$VoiceDesign,
  [string[]]$Only
)
$ErrorActionPreference = "Stop"
# `powershell -File install.ps1 -Only aux, verify` passes "aux," and "verify" as separate strings (the
# rest land in $args), so normalise every form: "aux,verify", "aux, verify", "aux verify".
$known = @("main", "aux", "voice-design", "frontend", "models", "verify")
$Only = @(((@($Only) + @($args)) -join ",") -split "[,\s]+" | Where-Object { $_ })
foreach ($o in $Only) { if ($known -notcontains $o) { Write-Host "Unknown component '$o'. Valid: $($known -join ', ')" -ForegroundColor Red; exit 2 } }
$Root = Split-Path -Parent $PSScriptRoot
$Backend = Join-Path $Root "backend"
$Frontend = Join-Path $Root "frontend"
$MainVenv = Join-Path $Backend ".venv"
$AuxVenv = Join-Path $Backend ".venv-aux"
. (Join-Path $PSScriptRoot "_common.ps1")

$parts = if ($Only) { @($Only) } else { @("main", "aux", "frontend", "models", "verify") }
if ($VoiceDesign -and $parts -notcontains "voice-design") { $parts += "voice-design" }
if ($SkipModels) { $parts = @($parts | Where-Object { $_ -ne "models" }) }
function Want([string]$p) { return $parts -contains $p }

$logDir = Join-Path $Root "data\logs"
New-Item -ItemType Directory -Force $logDir | Out-Null
$log = Join-Path $logDir ("install-{0:yyyyMMdd-HHmmss}.log" -f (Get-Date))
Start-Transcript -Path $log -Force | Out-Null
$current = "starting"
try {
  Write-Host "EchoMind installer - components: $($parts -join ', ')   (log: $log)"

  $current = "checking the install location"
  Write-Step "Checking install location"
  # The deepest file in the Python environments is ~163 characters below the project folder.
  # Without Windows long-path support, files beyond 260 characters are silently not written.
  $longPaths = (Get-ItemProperty 'HKLM:\SYSTEM\CurrentControlSet\Control\FileSystem' -Name LongPathsEnabled -ErrorAction SilentlyContinue).LongPathsEnabled
  if ($longPaths -ne 1 -and $Root.Length -gt 90) {
    throw @"
The EchoMind folder path is too long ($($Root.Length) characters):
  $Root
Windows long-path support is disabled, so some Python package files would not be written.
Fix ONE of these, then re-run the installer:
  * Move the folder somewhere shorter, e.g. C:\echomind
  * Or enable long paths (PowerShell as Administrator), then sign out and in:
      New-ItemProperty -Path 'HKLM:\SYSTEM\CurrentControlSet\Control\FileSystem' -Name LongPathsEnabled -Value 1 -PropertyType DWORD -Force
"@
  }
  Write-Ok "Path OK ($($Root.Length) characters; long paths enabled: $([bool]($longPaths -eq 1)))"

  $current = "checking prerequisites"
  Write-Step "Checking prerequisites"
  if (-not (Get-Command python -ErrorAction SilentlyContinue)) { throw "python not found. Install Python 3.10+ from https://www.python.org/downloads/ (tick 'Add to PATH')." }
  $pyver = (& python -c "import sys; print('%d.%d.%d' % sys.version_info[:3])").Trim()
  if ([version]$pyver -lt [version]"3.10") { throw "Python $pyver found; EchoMind's installer needs Python 3.10 or newer on PATH." }
  Write-Ok "Python $pyver (used only to run uv; EchoMind's environments use Python 3.11, provisioned by uv)"
  & python -m pip --version | Out-Null
  if ($LASTEXITCODE -ne 0) { throw "pip is not available for the system Python. Run: python -m ensurepip --upgrade" }
  if ((Want "frontend") -and -not (Get-Command npm -ErrorAction SilentlyContinue)) { throw "npm not found. Install Node.js 20+ from https://nodejs.org/." }

  $hasNvidia = $false
  if (-not $Cpu -and (Get-Command nvidia-smi -ErrorAction SilentlyContinue)) {
    $gpu = (nvidia-smi --query-gpu=name,memory.total --format=csv,noheader) 2>$null
    if ($LASTEXITCODE -eq 0 -and $gpu) { $hasNvidia = $true; Write-Ok "GPU: $gpu" }
  }
  if (-not $hasNvidia) { Write-Warn "No NVIDIA GPU detected (or -Cpu given): installing CPU-only PyTorch. Generation will be slower." }
  $index = if ($hasNvidia) { "https://download.pytorch.org/whl/cu124" } else { "https://download.pytorch.org/whl/cpu" }

  $current = "installing uv"
  Write-Step "Checking uv (Python package manager)"
  $hasUv = (& python -c "import importlib.util; print(importlib.util.find_spec('uv') is not None)").Trim() -eq "True"
  if (-not $hasUv) { $rc = Invoke-Logged "python" @("-m", "pip", "install", "--user", "--quiet", "--disable-pip-version-check", "uv"); if ($rc -ne 0) { throw "Could not install uv." } }
  Write-Ok "uv $((& (Get-UvExe) --version).Trim())"
  # Use the Windows certificate store (works behind antivirus / corporate TLS inspection).
  $env:UV_SYSTEM_CERTS = "1"
  $env:UV_HTTP_TIMEOUT = "900"

  Push-Location $Backend
  try {
    # Requirements files with +cu124 pins are rewritten for CPU-only installs (no BOM).
    function Get-LocalFile([string]$name) { return (Write-LocalRequirements $name $hasNvidia) }

    if (Want "main") {
      $current = "installing the main environment"
      Write-Step "Main environment (backend\.venv): PyTorch + speech models runtime (several GB on first install)"
      Initialize-Venv $MainVenv
      $uvArgs = @("-r", "requirements.txt", "-c", (Get-LocalFile "constraints.txt"))
      $lock = Get-LocalFile "requirements.lock.txt"; if ($lock) { $uvArgs += @("-c", $lock) }
      $uvArgs += @("--index-strategy", "unsafe-best-match", "--extra-index-url", $index)
      $rc = Install-IntoVenv $MainVenv $uvArgs
      if ($rc -ne 0) { throw "Main environment package installation failed (exit $rc)." }
    }

    if ((Want "aux") -or (Want "voice-design")) {
      $current = "installing the auxiliary environment"
      Write-Step "Auxiliary environment (backend\.venv-aux): Sound Effects / Voice Design runtime (transformers 4.x)"
      Initialize-Venv $AuxVenv
      $uvArgs = @("-r", (Get-LocalFile "requirements-aux.txt"))
      $lock = Get-LocalFile "requirements-aux.lock.txt"; if ($lock) { $uvArgs += @("-c", $lock) }
      $uvArgs += @("--index-strategy", "unsafe-best-match", "--extra-index-url", $index)
      $rc = Install-IntoVenv $AuxVenv $uvArgs
      if ($rc -ne 0) { throw "Auxiliary environment package installation failed (exit $rc)." }
    }

    if (Want "voice-design") {
      $current = "installing Voice Design (Parler-TTS)"
      Write-Step "Voice Design: Parler-TTS 0.2.3 (pinned PyPI release) into backend\.venv-aux"
      $uvArgs = @("-r", "requirements-voice-design.txt", "-c", (Get-LocalFile "requirements-aux.txt"))
      $lock = Get-LocalFile "requirements-aux.lock.txt"; if ($lock) { $uvArgs += @("-c", $lock) }
      $uvArgs += @("--index-strategy", "unsafe-best-match", "--extra-index-url", $index)
      $rc = Install-IntoVenv $AuxVenv $uvArgs
      if ($rc -ne 0) { throw "Voice Design installation failed (exit $rc)." }
    }
  } finally { Pop-Location }

  if (Want "frontend") {
    $current = "building the web interface"
    Write-Step "Web interface"
    Push-Location $Frontend
    try {
      $lockHash = (Get-FileHash "package-lock.json" -Algorithm SHA256).Hash
      $marker = "node_modules\.echomind-lock.sha256"
      if ((Test-Path $marker) -and ((Get-Content $marker -Raw).Trim() -eq $lockHash) -and (Test-Path "node_modules\.bin\vite.cmd")) {
        Write-Ok "node_modules up to date with package-lock.json - skipping npm ci"
      } else {
        $rc = Invoke-Logged "npm.cmd" @("ci", "--no-audit", "--no-fund")
        if ($rc -ne 0) { throw "npm ci failed (exit $rc)." }
        Set-Content $marker $lockHash
      }
      $rc = Invoke-Logged "npm.cmd" @("run", "build")
      if ($rc -ne 0) { throw "Frontend build failed (exit $rc)." }
    } finally { Pop-Location }
  }

  if (Want "models") {
    $current = "downloading models"
    Write-Step "Essential models (~7 GB; skipped if already downloaded; others download on first use)"
    Push-Location $Backend
    try { $rc = Invoke-VenvPython $MainVenv @("-m", "echomind.cli", "download", "--essential"); if ($rc -ne 0) { throw "Model download failed (exit $rc) - re-run to resume." } } finally { Pop-Location }
  }
  if (Want "voice-design") {
    $current = "downloading the Voice Design model"
    Write-Step "Voice Design model (parler-tts-mini-v1, ~3.5 GB; skipped if present)"
    Push-Location $Backend
    try { $rc = Invoke-VenvPython $MainVenv @("-m", "echomind.cli", "download", "parler-mini"); if ($rc -ne 0) { throw "Voice Design model download failed (exit $rc) - re-run to resume." } } finally { Pop-Location }
  }

  if ($PullLlm) {
    if (Get-Command ollama -ErrorAction SilentlyContinue) { Write-Step "Pulling gemma3:4b for agents and translation"; ollama pull gemma3:4b }
    else { Write-Warn "Ollama not found: install it from https://ollama.com to enable voice agents and dubbing translation." }
  }

  if (Want "verify") {
    $current = "verifying the installation"
    Write-Step "Verifying the installation"
    Push-Location $Backend
    try {
      if (Test-Path (Join-Path $MainVenv "pyvenv.cfg")) {
        $rc = Invoke-VenvPython $MainVenv @("-c", "import torch, fastapi, chatterbox.tts, chatterbox.vc, kokoro, faster_whisper, speechbrain.inference.speaker, demucs.pretrained, df.enhance, perth; assert perth.PerthImplicitWatermarker is not None, 'Perth watermarker unavailable'; import echomind.main; print('    main environment OK   torch', torch.__version__, '| CUDA', torch.cuda.is_available())")
        if ($rc -ne 0) { throw "The main Python environment is incomplete (see the error above)." }
      }
      if (Test-Path (Join-Path $AuxVenv "pyvenv.cfg")) {
        $rc = Invoke-VenvPython $AuxVenv @("-c", "import sys, torch, transformers, diffusers; from diffusers import AudioLDM2Pipeline; print('    aux environment OK    prefix', sys.prefix, '| transformers', transformers.__version__, '| diffusers', diffusers.__version__, '| CUDA', torch.cuda.is_available())")
        if ($rc -ne 0) { throw "The auxiliary Python environment is incomplete (see the error above)." }
        $rc = Invoke-VenvPython $AuxVenv @("-m", "pip", "--version")
        if ($rc -ne 0) { throw "pip does not work in the auxiliary environment." }
        if ((Want "voice-design") -or (Test-Path (Join-Path $AuxVenv "Lib\site-packages\parler_tts"))) {
          $rc = Invoke-VenvPython $AuxVenv @("-c", "import parler_tts, dac; from parler_tts import ParlerTTSForConditionalGeneration; print('    Voice Design OK       parler-tts', __import__('importlib.metadata').metadata.version('parler-tts'))")
          if ($rc -ne 0) { throw "Parler-TTS does not import in the auxiliary environment (see the error above)." }
        }
      }
      foreach ($v in @($MainVenv, $AuxVenv)) {
        if ((Test-Path (Join-Path $v "pyvenv.cfg")) -and -not (Test-Path (Join-Path $v "Scripts\python.exe"))) {
          Write-Warn "$(Split-Path $v -Leaf) has no python.exe launcher (blocked by security software?). EchoMind works through the base-interpreter fallback; start it with scripts\start.bat."
        }
      }
    } finally { Pop-Location }
  }

  Write-Step "Done"
  Write-Host "Start EchoMind with:  scripts\start.bat   (opens http://127.0.0.1:8766 in your browser)" -ForegroundColor Green
  Write-Host "Desktop shortcuts:    powershell -ExecutionPolicy Bypass -File scripts\create-shortcuts.ps1"
  Write-Host "Install log: $log"
} catch {
  Write-Host "`nINSTALL FAILED while $current" -ForegroundColor Red
  Write-Host "  $($_.Exception.Message)" -ForegroundColor Red
  Write-Host "  Full log: $log   - the installer is safe to re-run; completed steps are skipped." -ForegroundColor Red
  Stop-Transcript | Out-Null
  exit 1
}
Stop-Transcript | Out-Null
