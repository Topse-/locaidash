# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 Topse-
# This program is free software under the GNU Affero General Public License v3 (see LICENSE); WITHOUT ANY WARRANTY.
#
# Neutral stop script for the OpenCode server (counterpart of OpenCode-Server-start.ps1). Non-interactive.
# Stops ONLY the OpenCode server process (and its child processes):
#   1. the process from opencode-server.pid, if it still exists and looks like OpenCode;
#   2. otherwise the process that listens on the server port (default 4096), but only if it looks like OpenCode.
# Any other program on that port is left alone (exit 4). Deletes nothing except the pid file; the password file stays.
#
# Exit codes: 0 = stopped or was not running   2 = invalid settings
#             4 = the port is used by a program that is not OpenCode (not stopped)
#             6 = still listening after the stop attempt
[CmdletBinding()]
param(
    [string]$ToolsDir = '',
    [string]$ConfigFile = '',
    [int]$Port = 0
)
$ErrorActionPreference = 'Stop'
if (-not $ToolsDir) { $ToolsDir = $PSScriptRoot }
$cfg = $null
if (-not $ConfigFile) { $ConfigFile = Join-Path $ToolsDir 'opencode.config.json' }
if (Test-Path -LiteralPath $ConfigFile) {
    try { $cfg = Get-Content -LiteralPath $ConfigFile -Raw | ConvertFrom-Json } catch { $cfg = $null; $cfgError = $_.Exception.Message }
}
if (-not $Port) { if ($cfg -and $cfg.port) { $Port = [int]$cfg.port } else { $Port = 4096 } }
$PidFile = Join-Path $ToolsDir 'opencode-server.pid'

function Say([string]$m) { Write-Output ('[{0}] {1}' -f (Get-Date -Format 'HH:mm:ss'), $m) }
function Fail([int]$code, [string]$m) { Say "ERROR (exit $code): $m"; exit $code }
function Get-PortOwner([int]$p) {
    $c = @(Get-NetTCPConnection -LocalPort $p -State Listen -ErrorAction SilentlyContinue)
    if ($c.Count -gt 0) { return [int]$c[0].OwningProcess }
    return 0
}
function Test-OpenCodeProcess([int]$procId) {
    if ($procId -le 0) { return $false }
    $w = Get-CimInstance Win32_Process -Filter "ProcessId=$procId" -ErrorAction SilentlyContinue
    if (-not $w) { return $false }
    return ("$($w.Name) $($w.CommandLine) $($w.ExecutablePath)" -match 'opencode')
}

if ($cfgError) { Fail 2 "opencode.config.json is not valid JSON: $cfgError" }
if ($Port -lt 1 -or $Port -gt 65535) { Fail 2 "invalid port: $Port" }

$target = 0
if (Test-Path -LiteralPath $PidFile) {
    $txt = (Get-Content -LiteralPath $PidFile -Raw -ErrorAction SilentlyContinue)
    $n = 0
    if ($txt -and [int]::TryParse($txt.Trim(), [ref]$n) -and (Test-OpenCodeProcess $n)) { $target = $n }
}
if ($target -eq 0) {
    $owner = Get-PortOwner $Port
    if ($owner -gt 0) {
        if (Test-OpenCodeProcess $owner) { $target = $owner }
        else { Fail 4 "port $Port is used by process $owner, which does not look like OpenCode. Not stopped." }
    }
}
if ($target -eq 0) {
    Remove-Item -LiteralPath $PidFile -ErrorAction SilentlyContinue
    Say "No OpenCode server is running on port $Port."
    exit 0
}
Say "Stopping the OpenCode server (process $target and its children) ..."
$prevEap = $ErrorActionPreference; $ErrorActionPreference = 'Continue'   # taskkill writes to stderr for children that already ended
& taskkill.exe /PID $target /T /F 2>&1 | Out-Null
$ErrorActionPreference = $prevEap
$end = (Get-Date).AddSeconds(20)
while ((Get-Date) -lt $end -and (Get-PortOwner $Port) -gt 0) { Start-Sleep -Milliseconds 500 }
Remove-Item -LiteralPath $PidFile -ErrorAction SilentlyContinue
if ((Get-PortOwner $Port) -gt 0) { Fail 6 "port $Port still has a listener after the stop attempt." }
Say "OpenCode server stopped."
exit 0