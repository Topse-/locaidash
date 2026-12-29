# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 Topse-
# This program is free software under the GNU Affero General Public License v3 (see LICENSE); WITHOUT ANY WARRANTY.#
# Neutral start script for Strata. Non-interactive, no prompts. Uses ONLY Strata's own command line
# (strata.cmd), confirmed with "strata launch --help" on Windows:
#   strata launch --family F --model M [--context C] --yes --no-tui --access local
# --access local keeps everything on this PC. --yes lets Strata download a missing model (Strata
# announces it itself). --no-tui prints the address and returns instead of opening the monitor.
# --restart is never used: a model that already runs is not silently stopped or replaced - the
# script stops with exit 4 and you stop Strata first (Strata-stop.ps1).
# The dashboard passes -Family/-Model/-Context from config.json (strata_models) plus at most
# one-time -Vision/-Parallel/-Kv/-Mtp/-Effort flags from the model settings; nothing else.
# Optional strata.config.json next to this script: strata_cmd, profile, min_model_gb (default 4),
# timeout_sec (default 900): it bounds the launch call - raise it when a big model download needs
# more time. Logs: logs\strata-start-*.out.log/.err.log next to this script.
# Exit codes: 0 = launch returned   2 = missing arguments or invalid config   3 = strata.cmd not found
#             4 = a Strata service already holds a model   5 = launch failed   6 = no end in time
[CmdletBinding()]
param(
    [string]$Family = '',
    [string]$Model = '',
    [string]$Context = '',
    [string]$Vision = '',
    [int]$Parallel = 0,
    [string]$Kv = '',
    [string]$Mtp = '',
    [string]$Effort = '',
    [string]$ConfigFile = '',
    [string]$StrataCmd = ''
)
$ErrorActionPreference = 'Stop'
function Say([string]$m) { Write-Output ('[{0}] {1}' -f (Get-Date -Format 'HH:mm:ss'), $m) }
function Fail([int]$code, [string]$m) { Say "ERROR (exit $code): $m"; exit $code }
if (-not $Family -or -not $Model) { Fail 2 'Missing arguments. Call: Strata-start.ps1 -Family F -Model M [-Context C] [-Vision V] [-Parallel N] [-Kv K] [-Mtp on|off] [-Effort off|low|high|xhigh] (the dashboard fills Family/Model/Context from config.json strata_models).' }
$cfg = $null; $cfgError = ''
if (-not $ConfigFile) { $ConfigFile = Join-Path $PSScriptRoot 'strata.config.json' }
if (Test-Path -LiteralPath $ConfigFile) {
    try { $cfg = Get-Content -LiteralPath $ConfigFile -Raw | ConvertFrom-Json } catch { $cfgError = $_.Exception.Message }
}
if ($cfgError) { Fail 2 "strata.config.json is not valid JSON: $cfgError" }
if (-not $StrataCmd) { if ($cfg -and $cfg.strata_cmd) { $StrataCmd = [Environment]::ExpandEnvironmentVariables([string]$cfg.strata_cmd) } else { $StrataCmd = Join-Path $env:LOCALAPPDATA 'Strata\terminal\current\bin\strata.cmd' } }
if (-not $Profile) { if ($cfg -and $cfg.profile) { $Profile = [string]$cfg.profile } else { $Profile = 'app-1' } }
$MinGb = 4; if ($cfg -and $cfg.min_model_gb) { $MinGb = [double]$cfg.min_model_gb }
$Timeout = 900; if ($cfg -and $cfg.timeout_sec) { $Timeout = [int]$cfg.timeout_sec }
if (-not (Test-Path -LiteralPath $StrataCmd)) { Fail 3 "strata.cmd not found: $StrataCmd (set strata_cmd in strata.config.json)" }

# A running model is not replaced silently (no --restart): stop Strata first.
$held = @(Get-Process -Name strata -ErrorAction SilentlyContinue | Where-Object { $_.WorkingSet64 -gt ($MinGb * 1GB) })
if ($held.Count -gt 0) { Fail 4 ("a Strata service already holds a model in memory (process {0}, profile {1}). Stop Strata first (Strata-stop.ps1); this script never replaces a running model." -f $held[0].Id, $Profile) }

$Logs = Join-Path $PSScriptRoot 'logs'
New-Item -ItemType Directory -Path $Logs -Force | Out-Null
$stamp = Get-Date -Format 'yyyy-MM-dd_HHmmss'
$logOut = Join-Path $Logs "strata-start-$stamp.out.log"; $logErr = Join-Path $Logs "strata-start-$stamp.err.log"
$arg = @('launch', '--family', $Family, '--model', $Model, '--yes', '--no-tui', '--access', 'local', '--port', '8081')
if ($Context) { $arg += @('--context', $Context) }
if ($Vision) { $arg += @('--vision', $Vision) }
if ($Parallel -gt 0) { $arg += @('--parallel', "$Parallel") }
if ($Kv) { $arg += @('--kv', $Kv) }
if ($Mtp) { $arg += @('--mtp', $Mtp) }
if ($Effort) { $arg += @('--effort', $Effort) }
$what = "family $Family, model $Model"; if ($Context) { $what += ", context $Context" }
Say "Starting Strata (profile $Profile, $what). A missing model may be downloaded ..."
$proc = Start-Process -FilePath $StrataCmd -ArgumentList $arg -WindowStyle Hidden -RedirectStandardOutput $logOut -RedirectStandardError $logErr -PassThru
$null = $proc.Handle     # keeps ExitCode readable (Windows PowerShell 5.1)

$end = (Get-Date).AddSeconds($Timeout)
while ((Get-Date) -lt $end) {
    if ($proc.HasExited) {
        if ($proc.ExitCode -ne 0) {
            $tail = ''; if (Test-Path -LiteralPath $logErr) { $tail = (Get-Content -LiteralPath $logErr -Tail 20) -join "`n" }
            Fail 5 "strata launch ended with code $($proc.ExitCode).`n$tail Log: $logErr"
        }
        Say "strata launch returned (exit 0). Log: $logOut"
        exit 0
    }
    Start-Sleep -Milliseconds 500
}
if (-not $proc.HasExited) { & taskkill.exe /PID $proc.Id /T /F 2>&1 | Out-Null }
Fail 6 "strata launch did not end within $Timeout s (timeout_sec in strata.config.json). A big model download may need more. Log: $logErr"