# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 Topse-
# This program is free software under the GNU Affero General Public License v3 (see LICENSE); WITHOUT ANY WARRANTY.
#
# Neutral start script for Open WebUI, meant to be called by the locAIdash dashboard (hidden, no console)
# as well as by hand. Copy it (with owui.config.example.json -> owui.config.json) into your Open WebUI folder.
#
# - NON-INTERACTIVE: no prompts, no console needed. Status lines go to stdout (the dashboard logs them);
#   they are also appended to <OwuiDir>\logs\start-owui.log.
# - Starts   <VenvDir>\Scripts\open-webui.exe serve --host <BindHost> --port <Port>   in the background.
# - Clean environment: PYTHONHOME, PYTHONPATH and VIRTUAL_ENV are removed, DATA_DIR is set.
# - Open WebUI output goes to <OwuiDir>\logs\owui-<timestamp>.out.log / .err.log; PID in <OwuiDir>\owui.pid.
# - Waits for the port and for GET /health (timeout). Optional SearXNG step only if configured.
#
# Exit codes: 0 = running (started now or already healthy)   2 = invalid settings
#             3 = open-webui.exe not found                   4 = port is used by something that is not Open WebUI
#             5 = Open WebUI exited before it was ready      6 = timeout: port never opened (process left running)
#             7 = timeout: port open but /health never answered (process left running)
#
# Settings: parameters win over owui.config.json (next to this script), which wins over the defaults.
# No secrets belong in this file or in owui.config.json; set API connections in the Open WebUI admin UI.
[CmdletBinding()]
param(
    [string]$OwuiDir = '',
    [string]$ConfigFile = '',
    [string]$VenvDir = '',
    [string]$DataDir = '',
    [string]$BindHost = '',
    [int]$Port = 0,
    [int]$TimeoutSec = 0
)
$ErrorActionPreference = 'Stop'
if (-not $OwuiDir) { $OwuiDir = $PSScriptRoot }

# ---------------------------------------------------------------- settings
$cfg = $null
if (-not $ConfigFile) { $ConfigFile = Join-Path $OwuiDir 'owui.config.json' }
if (Test-Path -LiteralPath $ConfigFile) {
    try { $cfg = Get-Content -LiteralPath $ConfigFile -Raw | ConvertFrom-Json }
    catch { $cfg = $null; $cfgError = $_.Exception.Message }
}
function Pick($param, $name, $default) {
    if ($param) { return $param }
    if ($cfg -and $cfg.PSObject.Properties[$name] -and $cfg.$name) { return $cfg.$name }
    return $default
}
function Rel([string]$p) { if ([IO.Path]::IsPathRooted($p)) { $p } else { Join-Path $OwuiDir $p } }

$VenvDir = Rel (Pick $VenvDir 'venv_dir' '.venv')
$DataDir = Rel (Pick $DataDir 'data_dir' 'data')
$BindHost = [string](Pick $BindHost 'host' '127.0.0.1')
$Port = [int](Pick $Port 'port' 3000)
$TimeoutSec = [int](Pick $TimeoutSec 'timeout_sec' 180)
$LogDir = Join-Path $OwuiDir 'logs'
$PidFile = Join-Path $OwuiDir 'owui.pid'
$Exe = Join-Path $VenvDir 'Scripts\open-webui.exe'
$ProbeHost = if ($BindHost -in @('0.0.0.0', '::', '[::]', '')) { '127.0.0.1' } else { $BindHost }

# ---------------------------------------------------------------- helpers (stdout only, no console needed)
function Say([string]$m) {
    $line = '[{0}] {1}' -f (Get-Date -Format 'HH:mm:ss'), $m
    Write-Output $line
    try {
        if (-not (Test-Path -LiteralPath $LogDir)) { New-Item -ItemType Directory -Force -Path $LogDir | Out-Null }
        Add-Content -LiteralPath (Join-Path $LogDir 'start-owui.log') -Value $line -Encoding UTF8
    } catch { }
}
function Fail([int]$code, [string]$m) { Say "ERROR (exit $code): $m"; exit $code }
function Test-Port([string]$h, [int]$p) {
    $c = New-Object System.Net.Sockets.TcpClient
    try { $t = $c.ConnectAsync($h, $p); return ($t.Wait(1000) -and $c.Connected) } catch { return $false } finally { $c.Close() }
}
function Test-Health([string]$h, [int]$p) {
    try { $r = Invoke-WebRequest -Uri "http://${h}:$p/health" -UseBasicParsing -TimeoutSec 3; return ($r.StatusCode -eq 200) }
    catch { return $false }
}
function Show-Tail([string]$path, [string]$label) {
    if (-not (Test-Path -LiteralPath $path)) { return }
    $lines = @(Get-Content -LiteralPath $path -Tail 20 -ErrorAction SilentlyContinue)
    if ($lines.Count -eq 0) { return }
    Say "--- last lines of $label ---"
    foreach ($l in $lines) { Say (($l -replace '(?i)((?:api[_-]?key|token|secret|password)["''\s:=]+)\S+', '$1***')) }
}

# ---------------------------------------------------------------- checks
if ($cfgError) { Fail 2 "owui.config.json is not valid JSON: $cfgError" }
if ($Port -lt 1 -or $Port -gt 65535) { Fail 2 "invalid port: $Port" }
if ($TimeoutSec -lt 5) { Fail 2 "invalid timeout_sec: $TimeoutSec" }
if (-not (Test-Path -LiteralPath $Exe)) {
    Fail 3 "open-webui.exe not found: $Exe  (create the venv and run 'pip install open-webui', or set venv_dir in owui.config.json)"
}
if (Test-Port $ProbeHost $Port) {
    if (Test-Health $ProbeHost $Port) { Say "Open WebUI already runs on port $Port."; exit 0 }
    Fail 4 "port $Port is already used by a program that does not answer like Open WebUI (/health)."
}

# ---------------------------------------------------------------- optional SearXNG (only if configured)
if ($cfg -and $cfg.searxng_port) {
    $sp = [int]$cfg.searxng_port
    if (-not (Test-Port '127.0.0.1' $sp)) {
        if ($cfg.searxng_start -and (Test-Path -LiteralPath $cfg.searxng_start)) {
            Say "Starting SearXNG ($($cfg.searxng_start)) ..."
            Start-Process -FilePath 'powershell.exe' -WindowStyle Hidden `
                -ArgumentList @('-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass', '-File', [string]$cfg.searxng_start) | Out-Null
            $end = (Get-Date).AddSeconds(60)
            while ((Get-Date) -lt $end -and -not (Test-Port '127.0.0.1' $sp)) { Start-Sleep -Seconds 1 }
        }
    }
    if (Test-Port '127.0.0.1' $sp) { Say "SearXNG answers on port $sp." }
    else { Say "WARNING: SearXNG does not answer on port $sp; continuing without it." }
    if ($cfg.searxng_url) { $env:SEARXNG_QUERY_URL = [string]$cfg.searxng_url }
}

# ---------------------------------------------------------------- start
foreach ($n in 'PYTHONHOME', 'PYTHONPATH', 'VIRTUAL_ENV') { Remove-Item -LiteralPath "Env:$n" -ErrorAction SilentlyContinue }
$env:DATA_DIR = $DataDir
$env:PYTHONUTF8 = '1'
$env:PYTHONUNBUFFERED = '1'
if ($cfg -and $cfg.env) {   # optional extra non-secret environment variables
    foreach ($prop in $cfg.env.PSObject.Properties) {
        if ($prop.Name -match '^[A-Za-z_][A-Za-z0-9_]*$') { Set-Item -LiteralPath ("Env:" + $prop.Name) -Value ([string]$prop.Value) }
    }
}
New-Item -ItemType Directory -Force -Path $LogDir, $DataDir | Out-Null
$stamp = Get-Date -Format 'yyyy-MM-dd_HHmmss'
$OutLog = Join-Path $LogDir "owui-$stamp.out.log"
$ErrLog = Join-Path $LogDir "owui-$stamp.err.log"
Say "Starting Open WebUI: $Exe serve --host $BindHost --port $Port (data: $DataDir)"
try {
    $proc = Start-Process -FilePath $Exe -ArgumentList @('serve', '--host', $BindHost, '--port', [string]$Port) `
        -WorkingDirectory $OwuiDir -WindowStyle Hidden -RedirectStandardOutput $OutLog -RedirectStandardError $ErrLog -PassThru
} catch { Fail 5 "could not start process: $($_.Exception.Message)" }
$null = $proc.Handle   # keep the handle so ExitCode stays readable after the process ends
Set-Content -LiteralPath $PidFile -Value $proc.Id -Encoding ASCII
Say "Process id $($proc.Id) (pid file: $PidFile). Logs: $OutLog / $ErrLog"

# ---------------------------------------------------------------- wait for port, then /health
$end = (Get-Date).AddSeconds($TimeoutSec)
$portUp = $false
while ((Get-Date) -lt $end) {
    if ($proc.HasExited) {
        Show-Tail $ErrLog 'err.log'; Show-Tail $OutLog 'out.log'
        Remove-Item -LiteralPath $PidFile -ErrorAction SilentlyContinue
        Fail 5 "Open WebUI exited early with code $($proc.ExitCode) before it was ready."
    }
    if (-not $portUp -and (Test-Port $ProbeHost $Port)) { $portUp = $true; Say "Port $Port is open, waiting for /health ..." }
    if ($portUp -and (Test-Health $ProbeHost $Port)) { Say "Open WebUI is ready: http://${ProbeHost}:$Port/"; exit 0 }
    Start-Sleep -Seconds 1
}
Show-Tail $ErrLog 'err.log'; Show-Tail $OutLog 'out.log'
if ($portUp) { Fail 7 "port $Port is open but /health did not answer within $TimeoutSec s (process $($proc.Id) left running)." }
Fail 6 "port $Port did not open within $TimeoutSec s (process $($proc.Id) left running; see the logs above)."