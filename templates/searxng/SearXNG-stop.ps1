# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 Topse-
# This program is free software under the GNU Affero General Public License v3 (see LICENSE); WITHOUT ANY WARRANTY.#
# Neutral stop script for the local SearXNG (counterpart of SearXNG-start.ps1). Non-interactive.
# Stops ONLY the SearXNG server (granian / searx): the process from searxng.pid, else the listener on the port,
# but only if its command line contains granian or searx. Anything else on that port is left alone (exit 4).
# Exit codes: 0 = stopped or not running   2 = invalid settings   4 = port used by something else   6 = still listening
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
$PidFile = Join-Path $Root 'searxng.pid'

function Say([string]$m) { Write-Output ('[{0}] {1}' -f (Get-Date -Format 'HH:mm:ss'), $m) }
function Fail([int]$code, [string]$m) { Say "ERROR (exit $code): $m"; exit $code }
function Get-PortOwner([int]$p) {
    $c = @(Get-NetTCPConnection -LocalPort $p -State Listen -ErrorAction SilentlyContinue)
    if ($c.Count -gt 0) { return [int]$c[0].OwningProcess }
    return 0
}
function Test-Searx([int]$procId) {
    if ($procId -le 0) { return $false }
    $w = Get-CimInstance Win32_Process -Filter "ProcessId=$procId" -ErrorAction SilentlyContinue
    if (-not $w) { return $false }
    return ("$($w.Name) $($w.CommandLine)" -match 'granian|searx')
}
if ($cfgError) { Fail 2 "searxng.config.json is not valid JSON: $cfgError" }
if ($Port -lt 1 -or $Port -gt 65535) { Fail 2 "invalid port: $Port" }

$target = 0
if (Test-Path -LiteralPath $PidFile) {
    $txt = Get-Content -LiteralPath $PidFile -Raw -ErrorAction SilentlyContinue; $n = 0
    if ($txt -and [int]::TryParse($txt.Trim(), [ref]$n) -and (Test-Searx $n)) { $target = $n }
}
if ($target -eq 0) {
    $owner = Get-PortOwner $Port
    if ($owner -gt 0) {
        if (Test-Searx $owner) { $target = $owner } else { Fail 4 "port $Port is used by process $owner, which does not look like SearXNG. Not stopped." }
    }
}
if ($target -eq 0) { Remove-Item -LiteralPath $PidFile -ErrorAction SilentlyContinue; Say "No SearXNG is running on port $Port."; exit 0 }
Say "Stopping SearXNG (process $target and its children) ..."
$prevEap = $ErrorActionPreference; $ErrorActionPreference = 'Continue'   # taskkill writes to stderr for children that already ended
& taskkill.exe /PID $target /T /F 2>&1 | Out-Null
$ErrorActionPreference = $prevEap
$end = (Get-Date).AddSeconds(20)
while ((Get-Date) -lt $end -and (Get-PortOwner $Port) -gt 0) { Start-Sleep -Milliseconds 500 }
Remove-Item -LiteralPath $PidFile -ErrorAction SilentlyContinue
if ((Get-PortOwner $Port) -gt 0) { Fail 6 "port $Port still has a listener after the stop attempt." }
Say "SearXNG stopped."
exit 0