# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 Topse-
# This program is free software under the GNU Affero General Public License v3 (see LICENSE); WITHOUT ANY WARRANTY.
#
# Neutral stop script for Open WebUI (counterpart of start-owui.ps1). Non-interactive, no console needed.
# Stops ONLY the Open WebUI process (and the child processes it started):
#   1. the process from <OwuiDir>\owui.pid, if it still exists and looks like Open WebUI;
#   2. otherwise the process that listens on the Open WebUI port (default 3000), but only if its command
#      line looks like Open WebUI. Any other program on that port is left alone (exit 4).
# Other Python processes (other AI tools, search services, ...) are never touched.
#
# Exit codes: 0 = stopped or was not running   2 = invalid settings
#             4 = the port is used by a program that is not Open WebUI (not stopped)
#             6 = Open WebUI still listens after the stop attempt
[CmdletBinding()]
param(
    [string]$OwuiDir = '',
    [string]$ConfigFile = '',
    [string]$VenvDir = '',
    [int]$Port = 0
)
$ErrorActionPreference = 'Stop'
if (-not $OwuiDir) { $OwuiDir = $PSScriptRoot }

$cfg = $null
if (-not $ConfigFile) { $ConfigFile = Join-Path $OwuiDir 'owui.config.json' }
if (Test-Path -LiteralPath $ConfigFile) {
    try { $cfg = Get-Content -LiteralPath $ConfigFile -Raw | ConvertFrom-Json } catch { $cfg = $null; $cfgError = $_.Exception.Message }
}
function Pick($param, $name, $default) {
    if ($param) { return $param }
    if ($cfg -and $cfg.PSObject.Properties[$name] -and $cfg.$name) { return $cfg.$name }
    return $default
}
function Rel([string]$p) { if ([IO.Path]::IsPathRooted($p)) { $p } else { Join-Path $OwuiDir $p } }
$VenvDir = Rel (Pick $VenvDir 'venv_dir' '.venv')
$Port = [int](Pick $Port 'port' 3000)
$LogDir = Join-Path $OwuiDir 'logs'
$PidFile = Join-Path $OwuiDir 'owui.pid'

function Say([string]$m) {
    $line = '[{0}] {1}' -f (Get-Date -Format 'HH:mm:ss'), $m
    Write-Output $line
    try {
        if (-not (Test-Path -LiteralPath $LogDir)) { New-Item -ItemType Directory -Force -Path $LogDir | Out-Null }
        Add-Content -LiteralPath (Join-Path $LogDir 'start-owui.log') -Value $line -Encoding UTF8
    } catch { }
}
function Fail([int]$code, [string]$m) { Say "ERROR (exit $code): $m"; exit $code }
function Get-PortOwner([int]$p) {
    $c = @(Get-NetTCPConnection -LocalPort $p -State Listen -ErrorAction SilentlyContinue)
    if ($c.Count -gt 0) { return [int]$c[0].OwningProcess }
    return 0
}
# true if the process looks like Open WebUI (command line or executable mentions open-webui / open_webui or lies in the venv)
function Test-OwuiProcess([int]$procId) {
    if ($procId -le 0) { return $false }
    $w = Get-CimInstance Win32_Process -Filter "ProcessId=$procId" -ErrorAction SilentlyContinue
    if (-not $w) { return $false }
    $text = "$($w.CommandLine) $($w.ExecutablePath)"
    return ($text -match 'open[-_]webui') -or $text.ToLower().Contains($VenvDir.ToLower())
}

if ($cfgError) { Fail 2 "owui.config.json is not valid JSON: $cfgError" }
if ($Port -lt 1 -or $Port -gt 65535) { Fail 2 "invalid port: $Port" }

$target = 0
if (Test-Path -LiteralPath $PidFile) {
    $txt = (Get-Content -LiteralPath $PidFile -Raw -ErrorAction SilentlyContinue)
    $n = 0
    if ($txt -and [int]::TryParse($txt.Trim(), [ref]$n) -and (Test-OwuiProcess $n)) { $target = $n }
}
if ($target -eq 0) {
    $owner = Get-PortOwner $Port
    if ($owner -gt 0) {
        if (Test-OwuiProcess $owner) { $target = $owner }
        else { Fail 4 "port $Port is used by process $owner, which does not look like Open WebUI. Not stopped." }
    }
}
if ($target -eq 0) {
    Remove-Item -LiteralPath $PidFile -ErrorAction SilentlyContinue
    Say "Open WebUI is not running."
    exit 0
}

Say "Stopping Open WebUI (process $target and its children) ..."
$prevEap = $ErrorActionPreference; $ErrorActionPreference = 'Continue'   # taskkill writes to stderr for children that already ended
& taskkill.exe /PID $target /T /F 2>&1 | Out-Null
$ErrorActionPreference = $prevEap
$end = (Get-Date).AddSeconds(30)
while ((Get-Date) -lt $end -and (Get-PortOwner $Port) -gt 0) { Start-Sleep -Milliseconds 500 }
Remove-Item -LiteralPath $PidFile -ErrorAction SilentlyContinue
if ((Get-PortOwner $Port) -gt 0) { Fail 6 "port $Port still has a listener after the stop attempt." }
Say "Open WebUI stopped."
exit 0