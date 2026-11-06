<#
.SYNOPSIS
  Optional: installs the Voice Design engine (Parler-TTS 0.2.3, pinned PyPI release) into backend\.venv-aux
  and downloads its model (~3.5 GB). Equivalent to: scripts\install.ps1 -Only aux,voice-design,verify

.DESCRIPTION
  Parler-TTS needs transformers 4.x while Chatterbox needs 5.x, so it runs in the auxiliary environment
  as a subprocess (the same environment Sound Effects uses). See backend\requirements-voice-design.txt
  for the reviewed, pinned packages.
#>
$ErrorActionPreference = "Stop"
& (Join-Path $PSScriptRoot "install.ps1") -Only aux, voice-design, verify
exit $LASTEXITCODE
