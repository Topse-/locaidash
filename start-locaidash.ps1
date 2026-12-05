# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 Topse-
# This program is free software under the GNU Affero General Public License v3 (see LICENSE); WITHOUT ANY WARRANTY.
# Starts locAIdash in the background (pythonw, no window) if it is not already running.
# Reads port, TLS setting and Python path from config.json next to this script.
param([switch]$Browser)
$ErrorActionPreference = 'Stop'
$Root = $PSScriptRoot
$App = Join-Path $Root 'locaidash.py'
$Cfg = Get-Content (Join-Path $Root 'config.json') -Raw | ConvertFrom-Json
$Port = [int]$Cfg.port
$Scheme = if ($Cfg.tls -and $Cfg.tls.enabled) { 'https' } else { 'http' }
$PyW = if ($Cfg.python_exe) { $Cfg.python_exe } else { 'pythonw.exe' }

function Test-Up {
    $c = New-Object System.Net.Sockets.TcpClient
    try { $t = $c.ConnectAsync('127.0.0.1', $Port); return ($t.Wait(1500) -and $c.Connected) } catch { return $false } finally { $c.Close() }
}

if (Test-Up) {
    Write-Host "Port $Port is already in use (locAIdash running?)."
} else {
    Start-Process -FilePath $PyW -ArgumentList @("`"$App`"") -WorkingDirectory $Root -WindowStyle Hidden
    for ($i = 0; $i -lt 20 -and -not (Test-Up); $i++) { Start-Sleep -Milliseconds 500 }
    if (Test-Up) { Write-Host "locAIdash started: ${Scheme}://127.0.0.1:$Port/" -ForegroundColor Green }
    else { Write-Host "locAIdash does not answer. Log: $(Join-Path $Root 'logs\locaidash-actions.log')" -ForegroundColor Red }
}
if ($Browser) { Start-Process "${Scheme}://127.0.0.1:$Port/" }
