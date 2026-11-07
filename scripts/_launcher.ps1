# Helpers for the background launcher (start.ps1 / stop.ps1). Dot-source after _common.ps1.
# Windows PowerShell 5.1 compatible. Keep this file ASCII-only: PowerShell 5.1 reads BOM-less files as ANSI.
#
# What counts as an EchoMind process (nothing else is ever stopped):
#  * a server recorded by start.ps1 in data\run\launcher.json, matched by process id AND start time AND
#    program path (so a recycled process id can never match);
#  * a backend started some other way: a python process running "echomind.cli serve" that has loaded
#    libraries from THIS project's backend\.venv;
#  * a web UI started some other way: a node process running Vite from THIS project's frontend folder;
#  * child processes of the above (FFmpeg, the sound-effects worker, esbuild), but only if they were
#    created after their parent (another guard against recycled process ids).

$script:LauncherLogPath = $null

function Get-LauncherPaths([string]$Root) {
  $data = $env:ECHOMIND_DATA_DIR
  if (-not $data) { $data = Join-Path $Root "data" }
  elseif (-not [IO.Path]::IsPathRooted($data)) { $data = [IO.Path]::GetFullPath((Join-Path (Join-Path $Root "backend") $data)) }
  $logs = Join-Path $data "logs"
  $run = Join-Path $data "run"
  foreach ($d in @($logs, $run)) { if (-not (Test-Path $d)) { New-Item -ItemType Directory -Force -Path $d | Out-Null } }
  return @{
    Data = $data; Logs = $logs; Run = $run
    State = (Join-Path $run "launcher.json")
    LauncherLog = (Join-Path $logs "launcher.log")
    BackendOut = (Join-Path $logs "backend.out.log"); BackendErr = (Join-Path $logs "backend.err.log")
    UiOut = (Join-Path $logs "webui.out.log"); UiErr = (Join-Path $logs "webui.err.log")
  }
}

# ---------------------------------------------------------------- output + launcher log

function Start-LauncherLog($Paths, [string]$Action) {
  $script:LauncherLogPath = $Paths.LauncherLog
  try {
    if ((Test-Path $Paths.LauncherLog) -and (Get-Item $Paths.LauncherLog).Length -gt 1MB) {
      Move-Item $Paths.LauncherLog "$($Paths.LauncherLog).1" -Force
    }
  } catch { }
  Write-LauncherLog ("---- {0} (PowerShell {1}, user {2})" -f $Action, $PSVersionTable.PSVersion, $env:USERNAME)
}

function Write-LauncherLog([string]$Message) {
  if (-not $script:LauncherLogPath) { return }
  $line = "{0:yyyy-MM-dd HH:mm:ss} [{1}] {2}" -f (Get-Date), $PID, $Message
  # Two launchers (e.g. a double double-click) can write at the same moment: retry briefly on a sharing conflict.
  for ($i = 0; $i -lt 40; $i++) {
    try { Add-Content -Path $script:LauncherLogPath -Value $line -Encoding UTF8 -ErrorAction Stop; return } catch { Start-Sleep -Milliseconds 25 }
  }
}

function Write-Line([string]$Message, [string]$Color = "Gray") {
  Write-Host $Message -ForegroundColor $Color
  Write-LauncherLog $Message.Trim()
}

function Show-LogTail([string]$Path, [int]$Lines = 25) {
  if (-not (Test-Path $Path)) { return }
  $tail = @(Get-Content $Path -Tail $Lines -Encoding UTF8 -ErrorAction SilentlyContinue)
  if ($tail.Count -eq 0) { return }
  Write-Line "  --- last lines of $Path" DarkGray
  foreach ($l in $tail) { Write-Line "  | $l" DarkGray }
}

# Keep the previous run's console log as <name>.prev; if the file is still locked, use a dated name.
function Initialize-LogFile([string]$Path) {
  try {
    if (Test-Path $Path) { Move-Item $Path "$Path.prev" -Force }
    return $Path
  } catch {
    return ($Path -replace '\.log$', ("-{0:yyyyMMdd-HHmmss}.log" -f (Get-Date)))
  }
}

# ---------------------------------------------------------------- lock (one start/stop at a time)

function Enter-LauncherLock([string]$Root, [int]$TimeoutSec = 300) {
  $sha = [System.Security.Cryptography.SHA1]::Create()
  $bytes = $sha.ComputeHash([Text.Encoding]::UTF8.GetBytes($Root.ToLowerInvariant()))
  $name = "Local\EchoMindLauncher-" + (-join ($bytes[0..7] | ForEach-Object { $_.ToString("x2") }))
  $mutex = New-Object System.Threading.Mutex($false, $name)
  $got = $false
  try {
    $got = $mutex.WaitOne(0)
    if (-not $got) {
      Write-Line "  waiting  another EchoMind start or stop is in progress..." Yellow
      $got = $mutex.WaitOne([TimeSpan]::FromSeconds($TimeoutSec))
    }
  } catch {
    # AbandonedMutexException: the previous holder was closed mid-way; the lock is ours now
    $inner = $_.Exception
    while ($inner.InnerException) { $inner = $inner.InnerException }
    if ($inner -is [System.Threading.AbandonedMutexException]) { $got = $true } else { throw }
  }
  if (-not $got) { $mutex.Dispose(); throw "Another EchoMind start or stop has been running for over $TimeoutSec seconds. Close its window and try again." }
  return $mutex
}

function Exit-LauncherLock($Mutex) {
  if (-not $Mutex) { return }
  try { $Mutex.ReleaseMutex() } catch { }
  $Mutex.Dispose()
}

# ---------------------------------------------------------------- HTTP checks (loopback only, no proxy)

function Invoke-LocalHttp([string]$Url, [int]$TimeoutMs = 4000) {
  try {
    $req = [System.Net.HttpWebRequest]::Create($Url)
    $req.Proxy = $null
    $req.Timeout = $TimeoutMs
    $req.ReadWriteTimeout = $TimeoutMs
    $req.AllowAutoRedirect = $false
    $resp = $req.GetResponse()
    try {
      $reader = New-Object System.IO.StreamReader($resp.GetResponseStream())
      return @{ Ok = $true; Status = [int]$resp.StatusCode; Body = $reader.ReadToEnd() }
    } finally { $resp.Close() }
  } catch {
    $ex = $_.Exception
    while ($ex.InnerException -and -not ($ex -is [System.Net.WebException])) { $ex = $ex.InnerException }
    $status = 0
    if ($ex -is [System.Net.WebException] -and $ex.Response) { $status = [int]$ex.Response.StatusCode; $ex.Response.Close() }
    return @{ Ok = $false; Status = $status; Body = ""; Error = $ex.Message }
  }
}

# Returns EchoMind's version if an EchoMind backend answers at BaseUrl (directly or through the web UI proxy).
function Get-EchoMindHealth([string]$BaseUrl) {
  $r = Invoke-LocalHttp "$BaseUrl/api/health"
  if (-not $r.Ok -or $r.Status -ne 200) { return $null }
  try { $j = $r.Body | ConvertFrom-Json } catch { return $null }
  if ($j.status -eq "ok" -and $j.version) { return [string]$j.version }
  return $null
}

# True if the EchoMind web UI page is served at BaseUrl.
function Test-WebUi([string]$BaseUrl) {
  $r = Invoke-LocalHttp "$BaseUrl/" 8000
  return ($r.Ok -and $r.Status -eq 200 -and $r.Body -match "<title>EchoMind</title>")
}

# ---------------------------------------------------------------- ports

function Get-PortListeners([int]$Port) {
  # Listening/bound sockets: remote port 0. (Some Windows builds report a listener's State as an
  # invalid value, so "-State Listen" can silently miss it.) 127.0.0.1, 0.0.0.0 and :: collide with a
  # 127.0.0.1 server; ::1-only sockets do not.
  @(Get-NetTCPConnection -LocalPort $Port -ErrorAction SilentlyContinue |
    Where-Object { $_.RemotePort -eq 0 -and $_.LocalAddress -in @("127.0.0.1", "0.0.0.0", "::") })
}

function Test-PortFree([int]$Port) {
  $listener = $null
  try {
    # Plain bind (no exclusive use), like the servers themselves: connections still in TIME_WAIT from a
    # server that just stopped must not count as "in use".
    $listener = New-Object System.Net.Sockets.TcpListener([System.Net.IPAddress]::Loopback, $Port)
    $listener.Start()
  } catch { return $false }
  finally { if ($listener) { try { $listener.Stop() } catch { } } }
  return ((Get-PortListeners $Port).Count -eq 0)
}

function Get-PortOwnerText([int]$Port) {
  foreach ($c in Get-PortListeners $Port) {
    if ($c.OwningProcess -gt 0) {
      $p = Get-Process -Id $c.OwningProcess -ErrorAction SilentlyContinue
      if ($p) { return "$($p.ProcessName) (PID $($p.Id))" }
    }
  }
  return "another program"
}

# ---------------------------------------------------------------- state file

function Read-LauncherState([string]$Path) {
  if (-not (Test-Path $Path)) { return $null }
  try { return (Get-Content $Path -Raw -Encoding UTF8 | ConvertFrom-Json) } catch { return $null }
}

function Save-LauncherState([string]$Path, [string]$Root, $Backend, $Ui) {
  if (-not $Backend -and -not $Ui) { Remove-Item $Path -Force -ErrorAction SilentlyContinue; return }
  $state = [ordered]@{ version = 1; root = $Root; saved = (Get-Date).ToString("o"); backend = $Backend; ui = $Ui }
  ($state | ConvertTo-Json -Depth 4) | Set-Content -Path $Path -Encoding UTF8
}

function New-ProcessEntry([System.Diagnostics.Process]$Process, [int]$Port) {
  return [ordered]@{
    pid = $Process.Id
    started = [string]$Process.StartTime.ToUniversalTime().Ticks
    path = $Process.Path
    port = $Port
  }
}

# The live process for a recorded entry, or $null unless id, start time and program path all match.
function Get-RecordedProcess($Entry) {
  if (-not $Entry -or -not $Entry.pid) { return $null }
  $p = Get-Process -Id ([int]$Entry.pid) -ErrorAction SilentlyContinue
  if (-not $p) { return $null }
  try {
    if ([string]$p.StartTime.ToUniversalTime().Ticks -ne [string]$Entry.started) { return $null }
    if ($Entry.path -and ($p.Path -ine [string]$Entry.path)) { return $null }
  } catch { return $null }
  return $p
}

# ---------------------------------------------------------------- finding and stopping EchoMind processes

function Get-ProcessSnapshot {
  $map = @{}
  foreach ($p in Get-CimInstance -ClassName Win32_Process -Property ProcessId, ParentProcessId, Name, CommandLine, CreationDate) {
    $map[[int]$p.ProcessId] = $p
  }
  return $map
}

# Ids of all descendants of RootId (breadth first). A child must have been created after its parent.
function Get-DescendantIds([hashtable]$Snapshot, [int]$RootId) {
  $result = New-Object System.Collections.Generic.List[int]
  $queue = New-Object System.Collections.Generic.Queue[int]
  $queue.Enqueue($RootId)
  while ($queue.Count -gt 0) {
    $parentId = $queue.Dequeue()
    $parent = $Snapshot[$parentId]
    foreach ($p in $Snapshot.Values) {
      $id = [int]$p.ProcessId
      if ([int]$p.ParentProcessId -ne $parentId -or $id -eq $parentId -or $id -eq $RootId -or $result.Contains($id)) { continue }
      if ($parent -and $p.CreationDate -and $parent.CreationDate -and $p.CreationDate -lt $parent.CreationDate) { continue }
      $result.Add($id)
      $queue.Enqueue($id)
    }
  }
  return $result.ToArray()   # unrolled by the pipeline; callers wrap the call in @()
}

# True if the process has loaded libraries from THIS project's backend\.venv (works for the venv
# launcher and for the base-interpreter fallback alike).
function Test-UsesProjectVenv([int]$ProcessId, [string]$Root) {
  $venv = (Join-Path $Root "backend\.venv\").ToLowerInvariant()
  try { $modules = (Get-Process -Id $ProcessId -ErrorAction Stop).Modules } catch { return $false }
  foreach ($m in $modules) {
    if ($m.FileName -and $m.FileName.ToLowerInvariant().StartsWith($venv)) { return $true }
  }
  return $false
}

# EchoMind backends of THIS project that the launcher did not record (e.g. started by dev.ps1),
# on any port: python running "echomind.cli serve" with this project's backend\.venv loaded.
function Find-ProjectBackends([string]$Root) {
  @(Get-CimInstance -ClassName Win32_Process -Filter "Name='python.exe' OR Name='pythonw.exe'" | Where-Object {
      $_.CommandLine -match '-m\s+echomind\.cli\s+serve|echomind\.main:app' -and (Test-UsesProjectVenv ([int]$_.ProcessId) $Root)
    })
}

# Node processes running Vite from THIS project's frontend folder.
function Find-ProjectWebUi([string]$Root) {
  $front = (Join-Path $Root "frontend\node_modules\").ToLowerInvariant()
  @(Get-CimInstance -ClassName Win32_Process -Filter "Name='node.exe'" | Where-Object {
      $_.CommandLine -and $_.CommandLine.ToLowerInvariant().Contains($front) -and
      $_.CommandLine.ToLowerInvariant().Replace('/', '\') -match '\\vite\\bin\\vite\.js'
    })
}

# Stops RootId and its (verified) descendants. Returns @{ Stopped = n; Failed = @(messages) }.
function Stop-EchoMindTree([int]$RootId) {
  $snapshot = Get-ProcessSnapshot
  if (-not $snapshot.ContainsKey($RootId)) { return @{ Stopped = 0; Failed = @() } }
  $ids = @($RootId) + @(Get-DescendantIds $snapshot $RootId)
  $stopped = 0
  $failed = @()
  foreach ($id in $ids) {
    $info = $snapshot[$id]
    $p = Get-Process -Id $id -ErrorAction SilentlyContinue
    if (-not $p) { continue }
    # Same process as in the snapshot? (a recycled id would have a different start time)
    $same = $false
    try { $same = [Math]::Abs(($p.StartTime - $info.CreationDate).TotalSeconds) -lt 1 } catch { $same = $false }
    if (-not $same) { continue }
    try {
      Stop-Process -Id $id -Force -ErrorAction Stop
      $stopped++
      Write-LauncherLog ("stopped {0} (PID {1})" -f $info.Name, $id)
    } catch {
      # Children often exit on their own once their parent stops (esbuild quits when Vite does).
      # Only a process that is demonstrably still running counts as a failure.
      $message = $_.Exception.Message
      $still = $false
      $q = Get-Process -Id $id -ErrorAction SilentlyContinue
      if ($q) { try { $still = [Math]::Abs(($q.StartTime - $info.CreationDate).TotalSeconds) -lt 1 } catch { $still = $true } }
      if ($still) { $failed += ("{0} (PID {1}): {2}" -f $info.Name, $id, $message) }
      else { $stopped++; Write-LauncherLog ("{0} (PID {1}) had already exited" -f $info.Name, $id) }
    }
  }
  foreach ($id in $ids) { Wait-Process -Id $id -Timeout 10 -ErrorAction SilentlyContinue }
  return @{ Stopped = $stopped; Failed = $failed }
}

# ---------------------------------------------------------------- misc

# Run a native program with EAP=Continue (PowerShell 5.1 turns native stderr into errors) and capture its output.
function Invoke-Capture([string]$Exe, [string[]]$Arguments) {
  $eap = $ErrorActionPreference
  $ErrorActionPreference = "Continue"
  try {
    $out = @(& $Exe @Arguments 2>&1 | ForEach-Object { if ($_ -is [System.Management.Automation.ErrorRecord]) { $_.Exception.Message } else { "$_" } })
    return @{ Code = $LASTEXITCODE; Output = $out }
  } finally { $ErrorActionPreference = $eap }
}

# Wait until Check succeeds, the process exits, or the timeout passes. Prints dots while waiting.
function Wait-ForService([scriptblock]$Check, $Process, [int]$TimeoutSec, [string]$Label) {
  $sw = [Diagnostics.Stopwatch]::StartNew()
  Write-Host -NoNewline ("  waiting  for the {0} " -f $Label)
  while ($true) {
    if (& $Check) {
      Write-Host (" ready ({0:N0} s)" -f $sw.Elapsed.TotalSeconds) -ForegroundColor Green
      Write-LauncherLog ("{0} ready after {1:N1} s" -f $Label, $sw.Elapsed.TotalSeconds)
      return $true
    }
    if ($Process -and $Process.HasExited) {
      $code = "?"
      try { $code = $Process.ExitCode } catch { }
      Write-Host " it stopped (exit code $code)" -ForegroundColor Red
      Write-LauncherLog ("{0} exited during startup, exit code {1}" -f $Label, $code)
      return $false
    }
    if ($sw.Elapsed.TotalSeconds -ge $TimeoutSec) {
      Write-Host " no answer after $TimeoutSec s" -ForegroundColor Red
      Write-LauncherLog ("{0} did not answer within {1} s" -f $Label, $TimeoutSec)
      return $false
    }
    Write-Host -NoNewline "."
    Start-Sleep -Milliseconds 700
  }
}
