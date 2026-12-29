# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 Topse-
# This program is free software under the GNU Affero General Public License v3 (see LICENSE); WITHOUT ANY WARRANTY.#
# Thin wrapper for the neutral backup script (locaidash_backup.py). Windows PowerShell 5.1.
#   -Liste            list the parts (read-only, last stdout line is JSON)
#   -Auswahl id1,id2  back up exactly these parts
# Without -Auswahl all parts marked default are backed up.
# Settings: backup.config.json next to this script. Python: python_exe from the settings,
# else a real python from PATH (the Microsoft Store alias does not count).
# Exit codes come from the Python script: 0 ok, 1 file errors, 2 settings/selection,
# 3 target missing, too little space or snapshot name taken.
[CmdletBinding()]
param(
    [switch]$Liste,
    [string[]]$Auswahl
)
$ErrorActionPreference = 'Stop'
# UTF-8 out, so the Python bytes reach the caller unchanged.
try { [Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false) } catch { }

$here = $PSScriptRoot
if (-not $here) { $here = Split-Path -Parent $MyInvocation.MyCommand.Path }
$pyScript = Join-Path $here 'locaidash_backup.py'
$cfgPath = Join-Path $here 'backup.config.json'

if (-not (Test-Path -LiteralPath $pyScript -PathType Leaf)) {
    Write-Output 'backup.ps1: locaidash_backup.py not found next to this script.'
    exit 2
}

# python_exe from the settings (optional); %VARS% are expanded. Wrong or missing: PATH.
$py = $null
if (Test-Path -LiteralPath $cfgPath -PathType Leaf) {
    $cfg = $null
    try { $cfg = Get-Content -LiteralPath $cfgPath -Raw -Encoding UTF8 | ConvertFrom-Json } catch { $cfg = $null }
    if ($cfg -and $cfg.PSObject.Properties['python_exe']) {
        $pyExe = [Environment]::ExpandEnvironmentVariables([string]$cfg.python_exe)
        if ($pyExe) {
            if (Test-Path -LiteralPath $pyExe -PathType Leaf) { $py = $pyExe }
            else {
                Write-Output ('backup.ps1: python_exe from backup.config.json not found: ' + $pyExe)
                exit 2
            }
        }
    }
}
if (-not $py) {
    # A real Python 3.10+ from PATH. The Microsoft Store alias only starts the
    # Store; running a version check tells the real ones from the alias. The
    # probe must not end the script when the alias writes to stderr.
    $prevEap = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        $candidates = @(Get-Command python.exe -All -ErrorAction SilentlyContinue)
        foreach ($c in $candidates) {
            $src = $c.Source
            if (-not $src) { continue }
            try {
                & $src -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" 2>$null
                if ($LASTEXITCODE -eq 0) { $py = $src; break }
            } catch { }
        }
    } catch { }
    $ErrorActionPreference = $prevEap
}
if (-not $py) {
    Write-Output 'backup.ps1: no real Python found. Set python_exe in backup.config.json or install Python 3.10+.'
    exit 2
}

$pyArgs = @('-X', 'utf8', '-u', '-I', $pyScript)
if ($Liste) {
    & $py @pyArgs 'list'
    exit $LASTEXITCODE
}
if ($PSBoundParameters.ContainsKey('Auswahl')) {
    # -Auswahl was given: an empty value is an error, never the defaults.
    $sel = @($Auswahl | Where-Object { $_ }) -join ','
    if (-not $sel) {
        Write-Output 'backup.ps1: -Auswahl was given but is empty.'
        exit 2
    }
    & $py @pyArgs 'backup' '--select' $sel
    exit $LASTEXITCODE
}
& $py @pyArgs 'backup'
exit $LASTEXITCODE