# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 Topse-
# This program is free software under the GNU Affero General Public License v3 (see LICENSE); WITHOUT ANY WARRANTY.#
# Neutral stop script for Strata. Non-interactive. Uses ONLY Strata's own command line (strata.cmd):
#   strata launch --stop            stops what "strata launch" started
#   strata runtime stop --profile P stops the app profile (default app-1) that holds the loaded model
# It then waits until no strata process with a big working set (model in memory) is left. It kills nothing itself.
# The Strata START stays the official strata-desktop.exe (paths.strata_desktop in config.json); optionally
# a start script (paths.strata_start, template Strata-start.ps1) starts Strata with a configured model instead.
# Optional strata.config.json next to this script: strata_cmd, profile, min_model_gb (default 4), timeout_sec (120).
# Exit codes: 0 = stopped / nothing was running   3 = strata.cmd not found   6 = a Strata service still holds a model
[CmdletBinding()]
param(
    [string]$ConfigFile = '',
    [string]$StrataCmd = '',
    [string]$Profile = ''
)
$ErrorActionPreference = 'Stop'
$cfg = $null; $cfgError = ''
if (-not $ConfigFile) { $ConfigFile = Join-Path $PSScriptRoot 'strata.config.json' }
if (Test-Path -LiteralPath $ConfigFile) {
    try { $cfg = Get-Content -LiteralPath $ConfigFile -Raw | ConvertFrom-Json } catch { $cfgError = $_.Exception.Message }
}
if (-not $StrataCmd) { if ($cfg -and $cfg.strata_cmd) { $StrataCmd = [Environment]::ExpandEnvironmentVariables([string]$cfg.strata_cmd) } else { $StrataCmd = Join-Path $env:LOCALAPPDATA 'Strata\terminal\current\bin\strata.cmd' } }
if (-not $Profile) { if ($cfg -and $cfg.profile) { $Profile = [string]$cfg.profile } else { $Profile = 'app-1' } }
$MinGb = 4; if ($cfg -and $cfg.min_model_gb) { $MinGb = [double]$cfg.min_model_gb }
$Timeout = 120; if ($cfg -and $cfg.timeout_sec) { $Timeout = [int]$cfg.timeout_sec }

function Say([string]$m) { Write-Output ('[{0}] {1}' -f (Get-Date -Format 'HH:mm:ss'), $m) }
function Fail([int]$code, [string]$m) { Say "ERROR (exit $code): $m"; exit $code }
function Get-ModelProcs { @(Get-Process -Name strata -ErrorAction SilentlyContinue | Where-Object { $_.WorkingSet64 -gt ($MinGb * 1GB) }) }

if ($cfgError) { Fail 2 "strata.config.json is not valid JSON: $cfgError" }
if (-not (Test-Path -LiteralPath $StrataCmd)) { Fail 3 "strata.cmd not found: $StrataCmd (set strata_cmd in strata.config.json)" }

# "Nothing was loaded there" is not an error, so both ways run independently.
$prevEap = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
Say 'Stopping what "strata launch" started ...'
& $StrataCmd launch --stop 2>&1 | ForEach-Object { Say "  $_" }
$c1 = $LASTEXITCODE
Say "Stopping Strata app profile $Profile ..."
& $StrataCmd runtime stop --profile $Profile 2>&1 | ForEach-Object { Say "  $_" }
$c2 = $LASTEXITCODE
$ErrorActionPreference = $prevEap
Say "Exit codes: launch --stop = $c1, runtime stop = $c2 (0 = stopped, otherwise there was nothing to stop)."

$end = (Get-Date).AddSeconds($Timeout)
while ((Get-Date) -lt $end -and (Get-ModelProcs).Count -gt 0) { Start-Sleep -Seconds 3; Say '  waiting for the model to unload ...' }
$left = Get-ModelProcs
if ($left.Count -gt 0) { Fail 6 ("a Strata service still holds a model in memory (process {0}). Try: strata runtime cleanup" -f $left[0].Id) }
Say 'No Strata service with a model in memory is left.'
exit 0