# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 Topse-
# This program is free software under the GNU Affero General Public License v3 (see LICENSE); WITHOUT ANY WARRANTY.
# Stops only the Python process running locaidash.py from this folder. Deletes nothing.
$App = Join-Path $PSScriptRoot 'locaidash.py'
$pat = [regex]::Escape($App)
$procs = Get-CimInstance Win32_Process | Where-Object { $_.Name -match '^pythonw?\.exe$' -and $_.CommandLine -and $_.CommandLine -match $pat }
if (-not $procs) { Write-Host "locAIdash is not running." }
foreach ($p in $procs) { Stop-Process -Id $p.ProcessId -Force; Write-Host "locAIdash stopped (PID $($p.ProcessId))." }
