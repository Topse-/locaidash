# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 Topse-
# This program is free software under the GNU Affero General Public License v3 (see LICENSE); WITHOUT ANY WARRANTY.#
# Neutral start script for a local SearXNG (official searxng/searxng source + Granian). Non-interactive, no prompts.
# Binds to 127.0.0.1 only (default port 8888). Starts it in the background, writes searxng.pid and logs, and
# waits until it answers. Never installs anything and never creates scheduled tasks.
#
# Expected layout (default = folder of this script; see README.md for the one-time install):
#   <Root>\src            clone of https://github.com/searxng/searxng
#   <Root>\.venv          Python venv with granian and the SearXNG requirements
#   <Root>\settings.yml   your settings, with your own secret_key (never commit it)
# Optional searxng.config.json next to this script: root, port, timeout_sec. Parameters beat config beat defaults.
#
# Exit codes: 0 = running (or already running)   2 = invalid settings or port busy with something else
#             3 = venv / src / settings.yml missing   5 = process ended early   6 = no answer in time
[CmdletBinding()]
param(
    [string]$Root = '',
    [string]$ConfigFile = '',
    [int]$Port = 0
)
$ErrorActionPreference = 'Stop'
$here = $PSScriptRoot
$cfg = $null; $cfgError = ''
if (-not $ConfigFile) { $ConfigFile = Join-Path $here 'searxng.config.json' }
if (Test-Path -LiteralPath $ConfigFile) {
    try { $cfg = Get-Content -LiteralPath $ConfigFile -Raw | ConvertFrom-Json } catch { $cfgError = $_.Exception.Message }
}
if (-not $Root) { if ($cfg -and $cfg.root) { $Root = [Environment]::ExpandEnvironmentVariables([string]$cfg.root) } else { $Root = Join-Path $here 'searxng' } }
if (-not $Port) { if ($cfg -and $cfg.port) { $Port = [int]$cfg.port } else { $Port = 8888 } }
$Timeout = 60; if ($cfg -and $cfg.timeout_sec) { $Timeout = [int]$cfg.timeout_sec }
$HostAddr = '127.0.0.1'
$Src = Join-Path $Root 'src'; $VenvPy = Join-Path $Root '.venv\Scripts\python.exe'
$Settings = Join-Path $Root 'settings.yml'; $Logs = Join-Path $Root 'logs'; $PidFile = Join-Path $Root 'searxng.pid'

function Say([string]$m) { Write-Output ('[{0}] {1}' -f (Get-Date -Format 'HH:mm:ss'), $m) }
function Fail([int]$code, [string]$m) { Say "ERROR (exit $code): $m"; exit $code }
function Get-Listeners([int]$p) { @(Get-NetTCPConnection -LocalPort $p -State Listen -ErrorAction SilentlyContinue) }
function Test-Http([int]$p) {
    try { $r = [Net.WebRequest]::Create("http://${HostAddr}:$p/"); $r.Timeout = 5000; $x = $r.GetResponse(); $c = [int]$x.StatusCode; $x.Close(); return ($c -ge 200 -and $c -lt 400) } catch { return $false }
}

if ($cfgError) { Fail 2 "searxng.config.json is not valid JSON: $cfgError" }
if ($Port -lt 1 -or $Port -gt 65535) { Fail 2 "invalid port: $Port" }
if (-not (Test-Path -LiteralPath $VenvPy)) { Fail 3 "Python venv missing: $VenvPy (see templates/searxng/README.md)" }
if (-not (Test-Path -LiteralPath $Src)) { Fail 3 "SearXNG source folder missing: $Src (see templates/searxng/README.md)" }
if (-not (Test-Path -LiteralPath $Settings)) { Fail 3 "settings.yml missing: $Settings (see templates/searxng/README.md)" }
New-Item -ItemType Directory -Path $Logs -Force | Out-Null

$l = @(Get-Listeners $Port)
if ($l.Count -gt 0) {
    if (Test-Http $Port) { Say "SearXNG already runs on http://${HostAddr}:$Port"; exit 0 }
    Fail 2 "port $Port is busy, but nothing answers like SearXNG there."
}

$stamp = Get-Date -Format 'yyyy-MM-dd_HHmmss'
$logOut = Join-Path $Logs "searxng-$stamp.out.log"; $logErr = Join-Path $Logs "searxng-$stamp.err.log"
$env:SEARXNG_SETTINGS_PATH = $Settings; $env:SEARXNG_BIND_ADDRESS = $HostAddr
$env:SEARXNG_PORT = "$Port"; $env:SEARXNG_BASE_URL = "http://${HostAddr}:$Port"
$arg = @('-m', 'granian', '--interface', 'wsgi', '--host', $HostAddr, '--port', "$Port", '--workers', '1',
         '--blocking-threads', '8', '--backpressure', '32', '--no-ws', 'searx.webapp:application')
Say "Starting SearXNG on http://${HostAddr}:$Port ..."
$proc = Start-Process -FilePath $VenvPy -ArgumentList $arg -WorkingDirectory $Src -WindowStyle Hidden `
    -RedirectStandardOutput $logOut -RedirectStandardError $logErr -PassThru
$null = $proc.Handle     # keeps ExitCode readable (Windows PowerShell 5.1)
Set-Content -LiteralPath $PidFile -Value $proc.Id -Encoding ascii

$end = (Get-Date).AddSeconds($Timeout)
while ((Get-Date) -lt $end) {
    if ($proc.HasExited) {
        $tail = ''; if (Test-Path -LiteralPath $logErr) { $tail = (Get-Content -LiteralPath $logErr -Tail 20) -join "`n" }
        Remove-Item -LiteralPath $PidFile -ErrorAction SilentlyContinue
        Fail 5 "SearXNG ended with code $($proc.ExitCode).`n$tail"
    }
    Start-Sleep -Milliseconds 500
    if ((@(Get-Listeners $Port)).Count -gt 0 -and (Test-Http $Port)) { Say "SearXNG is running: http://${HostAddr}:$Port (process $($proc.Id))"; exit 0 }
}
if (-not $proc.HasExited) { & taskkill.exe /PID $proc.Id /T /F 2>&1 | Out-Null }
Fail 6 "SearXNG did not answer on port $Port within $Timeout s. Log: $logErr"