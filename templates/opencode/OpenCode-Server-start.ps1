# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 Topse-
# This program is free software under the GNU Affero General Public License v3 (see LICENSE); WITHOUT ANY WARRANTY.
#
# Neutral start script for the OpenCode server used by the OpenCode Phone app, started by the locAIdash
# dashboard (hidden, no console) or by hand. Copy it (and opencode.config.example.json as opencode.config.json)
# into the folder that locAIdash calls paths.tools_dir.
#
# - NON-INTERACTIVE: no prompts, no console needed. Status lines go to stdout (the dashboard logs them).
# - Starts   opencode serve --hostname <bind> --port <port>   hidden in the background (Start-Process -PassThru).
#   Output goes to opencode-server.log / opencode-server.err.log, the process id to opencode-server.pid.
# - Never binds to all interfaces (0.0.0.0): "bind" is 127.0.0.1 (default), a concrete IPv4 address, or
#   "auto-lan" (the PC's private LAN address). Use your LAN address only inside your home network or VPN.
# - Server password: read from a file (password_file; created with restricted rights if missing).
#   It is passed to the server process through its environment and never printed or logged.
# - Engine pick-up (automatic, same order as the dashboard's OpenCode rows): Basalt first - health at
#   http://127.0.0.1:8080, no API key needed - then the newest Strata runtime record
#   (*.ready.json), with the newest Strata instance file as fallback. If no model is
#   running anywhere the script exits 7 and starts nothing: start a model first (dashboard engine
#   rows), then run this script again. With Basalt the model is registered in the OpenCode config
#   via basalt-model.py ensure-opencode (basalt_helper in opencode.config.json).
# - Strata key pick-up (strata_pickup, default on): runtime records hold the current port; the key
#   comes from STRATA_API_KEY, the profile chain, or the instance file. Strata creates a new key at every start, so run this script again
#   (the dashboard does this after a Strata start) and the server gets STRATA_BASE_URL, STRATA_API_KEY and
#   OPENCODE_MODEL (strata/<model id>). The key lives only in the server's environment: it is never written to a
#   log, to stdout or to the dashboard. Your OpenCode config refers to it as {env:STRATA_API_KEY}.
#
# Exit codes: 0 = running (started now or already running)   2 = invalid settings or port used by another program
#             3 = opencode not found                          4 = password file problem
#             5 = server exited before it was ready           6 = timeout: not listening (process left running)
#             7 = no model is running (start Basalt or Strata with a model first)
[CmdletBinding()]
param(
    [string]$ToolsDir = '',
    [string]$ConfigFile = '',
    [int]$Port = 0,
    [string]$Bind = '',
    [string]$ProjectDir = ''
)
$ErrorActionPreference = 'Stop'
if (-not $ToolsDir) { $ToolsDir = $PSScriptRoot }

# ---------------------------------------------------------------- settings
$cfg = $null
if (-not $ConfigFile) { $ConfigFile = Join-Path $ToolsDir 'opencode.config.json' }
if (Test-Path -LiteralPath $ConfigFile) {
    try { $cfg = Get-Content -LiteralPath $ConfigFile -Raw | ConvertFrom-Json }
    catch { $cfg = $null; $cfgError = $_.Exception.Message }
}
function Pick($param, $name, $default) {
    if ($param) { return $param }
    if ($cfg -and $cfg.PSObject.Properties[$name] -and $null -ne $cfg.$name -and "$($cfg.$name)" -ne '') { return $cfg.$name }
    return $default
}
function Rel([string]$p) { if ([IO.Path]::IsPathRooted($p)) { $p } else { Join-Path $ToolsDir $p } }

$Port = [int](Pick $Port 'port' 4096)
$Bind = [string](Pick $Bind 'bind' '127.0.0.1')
$ProjectDir = [string](Pick $ProjectDir 'project_dir' $env:USERPROFILE)
$PwFile = Rel ([Environment]::ExpandEnvironmentVariables([string](Pick '' 'password_file' 'opencode-server.pw')))
$InstanceDir = [Environment]::ExpandEnvironmentVariables([string](Pick '' 'strata_instances_dir' '%USERPROFILE%\.strata\data\native-instances'))
$RuntimeDir = [Environment]::ExpandEnvironmentVariables([string](Pick '' 'strata_runtime_dir' '%LOCALAPPDATA%\Strata\runtime'))
$ProfilesDir = [Environment]::ExpandEnvironmentVariables([string](Pick '' 'strata_profiles_dir' '%APPDATA%\Strata\profiles'))
$StrataPickup = [bool](Pick '' 'strata_pickup' $true)
$BasaltPickup = [bool](Pick '' 'basalt_pickup' $true)
$BasaltHelper = [Environment]::ExpandEnvironmentVariables([string](Pick '' 'basalt_helper' ''))
$BasaltUrl = 'http://127.0.0.1:8080'   # Basalt listens here, fixed; no API key
$TimeoutSec = [int](Pick 0 'timeout_sec' 60)
$OcExe = [string](Pick '' 'opencode_exe' '')
$PidFile = Join-Path $ToolsDir 'opencode-server.pid'
$LogOut = Join-Path $ToolsDir 'opencode-server.log'
$LogErr = Join-Path $ToolsDir 'opencode-server.err.log'
$script:Secrets = @()

# ---------------------------------------------------------------- helpers (stdout only, no console needed)
function Mask([string]$m) {
    foreach ($s in $script:Secrets) { if ($s -and $s.Length -ge 8) { $m = $m.Replace($s, '***') } }
    return $m
}
function Say([string]$m) { Write-Output ('[{0}] {1}' -f (Get-Date -Format 'HH:mm:ss'), (Mask $m)) }
function Fail([int]$code, [string]$m) { Say "ERROR (exit $code): $m"; exit $code }
function Get-Listeners([int]$p) { @(Get-NetTCPConnection -LocalPort $p -State Listen -ErrorAction SilentlyContinue) }
function Get-Cmd([int]$procId) {
    $w = Get-CimInstance Win32_Process -Filter "ProcessId=$procId" -ErrorAction SilentlyContinue
    if ($w) { return "$($w.CommandLine) $($w.ExecutablePath)" }
    return ''
}
function Show-Tail([string]$path) {
    if (-not (Test-Path -LiteralPath $path)) { return }
    $lines = @(Get-Content -LiteralPath $path -Tail 15 -ErrorAction SilentlyContinue)
    if ($lines.Count -eq 0) { return }
    Say "--- last lines of $(Split-Path $path -Leaf) ---"
    foreach ($l in $lines) { Say $l }
}
function Get-LanIp {
    $gw = @(Get-NetRoute -DestinationPrefix '0.0.0.0/0' -ErrorAction SilentlyContinue | Select-Object -ExpandProperty InterfaceIndex -Unique)
    $cand = @(Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue | Where-Object {
        $_.IPAddress -match '^(10\.|192\.168\.|172\.(1[6-9]|2[0-9]|3[01])\.)' -and
        $_.InterfaceAlias -notmatch 'vEthernet|VPN|Loopback|WSL|Hyper-V|VirtualBox|VMware|Bluetooth' })
    $pick = $cand | Where-Object { $gw -contains $_.InterfaceIndex } | Select-Object -First 1
    if (-not $pick) { $pick = $cand | Select-Object -First 1 }
    if ($pick) { return $pick.IPAddress }
    return ''
}

# ---------------------------------------------------------------- checks
if ($cfgError) { Fail 2 "opencode.config.json is not valid JSON: $cfgError" }
if ($Port -lt 1 -or $Port -gt 65535) { Fail 2 "invalid port: $Port" }
if ($Bind -eq 'auto-lan') {
    $Bind = Get-LanIp
    if (-not $Bind) { Fail 2 "bind is 'auto-lan', but no private LAN address was found. Set an explicit IPv4 address in opencode.config.json." }
    Say "auto-lan: using the PC's private LAN address."
}
if ($Bind -in @('0.0.0.0', '::', '[::]', '*')) { Fail 2 "binding to all interfaces is not allowed. Use 127.0.0.1, a concrete LAN address or auto-lan." }
if ($Bind -ne 'localhost' -and $Bind -notmatch '^\d{1,3}(\.\d{1,3}){3}$') { Fail 2 "invalid bind address (use 127.0.0.1, a concrete IPv4 address or auto-lan)." }

$env:Path = [Environment]::GetEnvironmentVariable('Path', 'User') + ';' + [Environment]::GetEnvironmentVariable('Path', 'Machine')
if ($OcExe) {
    if (-not (Test-Path -LiteralPath $OcExe)) { Fail 3 "opencode_exe does not exist: $OcExe" }
    $oc = $OcExe
} else {
    $found = @(Get-Command opencode -All -ErrorAction SilentlyContinue)
    $pickOc = $found | Where-Object { $_.Source -match '\.(exe|cmd|bat)$' } | Select-Object -First 1
    if (-not $pickOc) { $pickOc = $found | Select-Object -First 1 }
    if (-not $pickOc) { Fail 3 "opencode was not found in PATH (install OpenCode, or set opencode_exe in opencode.config.json)." }
    $oc = $pickOc.Source
}

$l = @(Get-Listeners $Port)
if ($l.Count -gt 0) {
    $owner = [int]$l[0].OwningProcess
    $addr = $l[0].LocalAddress
    if ((Get-Cmd $owner) -match 'opencode' -and ($addr -eq $Bind -or ($Bind -eq 'localhost' -and $addr -eq '127.0.0.1'))) {
        Say "OpenCode server already runs on ${addr}:$Port."
        exit 0
    }
    Fail 2 "port $Port is already used by another program or on another address (${addr}). Stop it (OpenCode-Server-stop.ps1) or choose another port."
}

# ---------------------------------------------------------------- engine pick-up (Basalt first, then Strata)
# The server needs a running model. Basalt: health check (no API key). Strata: port and key from
# the newest instance file. If neither has a loaded model: exit 7, start nothing.
$modelId = $null; $engine = ''; $strataPort = $null; $key = $null
if ($BasaltPickup) {
    try {
        $h = Invoke-RestMethod -Uri "$BasaltUrl/health" -TimeoutSec 5
        if ($h.loaded -and $h.model) {
            $modelId = [string]$h.model; $engine = 'basalt'
            Say "Basalt found at $BasaltUrl, loaded model: $modelId (no API key needed)."
        } elseif ($h.loaded) {
            Say "WARNING: Basalt reports loaded but no model id - trying Strata."
        } else {
            Say "Basalt is running but no model is loaded - trying Strata."
        }
    } catch {
        Say "Basalt not reachable at $BasaltUrl - trying Strata."
    }
}
function Get-StrataReadyKey($j, $fileName) {
    if ($env:STRATA_API_KEY) { return [string]$env:STRATA_API_KEY }
    $profile = [string]$j.profile
    if (-not $profile -and $fileName -match '^(.*)-[0-9a-f]{32}\.ready\.json$') { $profile = $Matches[1] }
    if (-not $profile) { return $null }
    try {
        $profileJson = Get-Content -LiteralPath (Join-Path $ProfilesDir "$profile.json") -Raw | ConvertFrom-Json
        $src = [string]$profileJson.source_config
        if (-not $src) { return $null }
        $run = Get-Content -LiteralPath ([Environment]::ExpandEnvironmentVariables($src)) -Raw | ConvertFrom-Json
        return [string]$run.api_key
    } catch { return $null }
}
if (-not $engine -and $StrataPickup) {
    $candidates = @()
    foreach ($file in @(Get-ChildItem -LiteralPath $RuntimeDir -File -Filter '*.ready.json' -ErrorAction SilentlyContinue | Sort-Object LastWriteTime -Descending)) {
        try {
            $j = Get-Content -LiteralPath $file.FullName -Raw | ConvertFrom-Json
            if ($j.schema_version -eq 1 -and $j.instance_id -and $j.bound_port) {
                $candidates += [PSCustomObject]@{ Port = [int]$j.bound_port; Key = (Get-StrataReadyKey $j $file.Name) }
            }
        } catch { }
    }
    foreach ($file in @(Get-ChildItem -LiteralPath $InstanceDir -File -Filter '*.json' -ErrorAction SilentlyContinue | Sort-Object LastWriteTime -Descending)) {
        try {
            $j = Get-Content -LiteralPath $file.FullName -Raw | ConvertFrom-Json
            if ($j.port -and $j.api_key) { $candidates += [PSCustomObject]@{ Port = [int]$j.port; Key = [string]$j.api_key } }
        } catch { }
    }
    $lastError = 'no Strata record found'
    foreach ($cand in $candidates) {
        try {
            $params = @{ Uri = "http://127.0.0.1:$($cand.Port)/v1/models"; TimeoutSec = 10 }
            if ($cand.Key) { $params.Headers = @{ Authorization = "Bearer $($cand.Key)" } }
            $r = Invoke-RestMethod @params
            $ids = @($r.data | ForEach-Object { $_.id })
            if ($ids.Count -eq 0) { throw 'Strata is reachable but no model is loaded' }
            $strataPort = $cand.Port; $key = $cand.Key
            if ($key) { $script:Secrets += $key }
            $modelId = [string]$ids[0]; $engine = 'strata'
            Say "Strata found on port $strataPort, loaded model: $modelId."
            break
        } catch { $lastError = $_.Exception.Message }
    }
    if (-not $engine) { Say "Strata not usable ($lastError)." }
}
if (-not $engine) {
    Fail 7 'no model is running - start a model first (Basalt or Strata row in the dashboard), then start this script again.'
}
if ($engine -eq 'basalt' -and $BasaltHelper) {
    # Register the model in the OpenCode config (basalt-model.py ensure-opencode). Only a warning on
    # failure: the model is often registered already. Without basalt_helper this step is skipped.
    $pyExe = Get-Command py -ErrorAction SilentlyContinue
    $pyArgs = @('-3')
    if (-not $pyExe) { $pyExe = Get-Command python -ErrorAction SilentlyContinue; $pyArgs = @() }
    if (-not $pyExe -or -not (Test-Path -LiteralPath $BasaltHelper)) {
        Say "WARNING: basalt_helper not usable ($BasaltHelper) - the model was not registered in the OpenCode config. Set basalt_helper in opencode.config.json if OpenCode does not know the model."
    } else {
        $env:PYTHONIOENCODING = 'utf-8'
        $regOk = $false
        try {
            foreach ($l in @(& $pyExe.Source @pyArgs $BasaltHelper ensure-opencode --id $modelId)) {
                $t = [string]$l
                if ($t.Trim().StartsWith('{')) { try { $regOk = [bool](($t.Trim() | ConvertFrom-Json).ok) } catch { } }
            }
        } catch { }
        if ($regOk) { Say "OpenCode config: model $modelId is registered under provider basalt." }
        else { Say "WARNING: ensure-opencode did not confirm the model in the OpenCode config. The server starts anyway." }
    }
}

# ---------------------------------------------------------------- password (never printed)
if (-not (Test-Path -LiteralPath $PwFile)) {
    try {
        $chars = 'ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz23456789'
        $bytes = New-Object byte[] 32
        $rng = [System.Security.Cryptography.RandomNumberGenerator]::Create(); $rng.GetBytes($bytes); $rng.Dispose()
        $gen = -join ($bytes | ForEach-Object { $chars[$_ % $chars.Length] })
        New-Item -ItemType Directory -Force -Path (Split-Path $PwFile) | Out-Null
        [IO.File]::WriteAllText($PwFile, $gen, (New-Object Text.UTF8Encoding($false)))
        & icacls.exe $PwFile /inheritance:r /grant:r "$($env:USERNAME):(F)" | Out-Null
        Say "Created a new server password file (only your Windows account can read it): $PwFile"
    } catch { Fail 4 "could not create the password file: $($_.Exception.Message)" }
}
$pw = ([IO.File]::ReadAllText($PwFile)).Trim()
if ($pw.Length -lt 16) { Fail 4 "the password in $PwFile is shorter than 16 characters." }
$script:Secrets += $pw

if (-not (Test-Path -LiteralPath $ProjectDir)) { $ProjectDir = $env:USERPROFILE }

# ---------------------------------------------------------------- start (environment only for the server process)
$env:OPENCODE_PASSWORD = $pw
$env:OPENCODE_SERVER_PASSWORD = $pw
if ($engine -eq 'basalt') {
    $env:OPENCODE_MODEL = "basalt/$modelId"    # no API key: Basalt listens on 127.0.0.1:8080
} else {
    if ($strataPort) { $env:STRATA_BASE_URL = "http://127.0.0.1:$strataPort/v1" }
    if ($key) { $env:STRATA_API_KEY = $key }
    $env:OPENCODE_MODEL = "strata/$modelId"
}
Say "Starting OpenCode server on ${Bind}:$Port with model $env:OPENCODE_MODEL (project folder: $ProjectDir)"
try {
    $p = Start-Process -FilePath $oc -ArgumentList @('serve', '--hostname', $Bind, '--port', "$Port") `
        -WorkingDirectory $ProjectDir -WindowStyle Hidden -PassThru -RedirectStandardOutput $LogOut -RedirectStandardError $LogErr
} catch { Fail 5 "could not start the process: $(Mask $_.Exception.Message)" }
finally {
    foreach ($n in 'OPENCODE_PASSWORD', 'OPENCODE_SERVER_PASSWORD', 'STRATA_API_KEY') { Remove-Item -LiteralPath "Env:$n" -ErrorAction SilentlyContinue }
}
$null = $p.Handle   # keep the handle so ExitCode stays readable after the process ends
Set-Content -LiteralPath $PidFile -Value $p.Id -Encoding ASCII

$end = (Get-Date).AddSeconds($TimeoutSec)
while ((Get-Date) -lt $end) {
    if ($p.HasExited) {
        Show-Tail $LogErr; Show-Tail $LogOut
        Remove-Item -LiteralPath $PidFile -ErrorAction SilentlyContinue
        Fail 5 "the OpenCode server exited early with code $($p.ExitCode)."
    }
    if (@(Get-Listeners $Port | Where-Object { $_.LocalAddress -eq $Bind -or ($Bind -eq 'localhost' -and $_.LocalAddress -eq '127.0.0.1') }).Count -gt 0) {
        Say "OpenCode server is running: http://${Bind}:$Port (process $($p.Id)). User name: opencode; password: see $PwFile"
        exit 0
    }
    Start-Sleep -Milliseconds 500
}
Show-Tail $LogErr; Show-Tail $LogOut
Fail 6 "the server did not listen on ${Bind}:$Port within $TimeoutSec s (process $($p.Id) left running)."