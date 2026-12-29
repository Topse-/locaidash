# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 Topse-
# This program is free software under the GNU Affero General Public License v3 (see LICENSE); WITHOUT ANY WARRANTY.#
# Thin wrapper for the neutral restore script (locaidash_restore.py). Windows PowerShell 5.1.
#   -Echt                 really write; without it a trial run that writes nothing
#   -Snapshot NAME        restore from this snapshot (default: the newest complete one)
#   -TestTarget DIR       map C:\x to <dir>\C\x, touch nothing else
# Settings: backup.config.json next to this script. Python: python_exe from the settings,
# else a real python from PATH (the Microsoft Store alias does not count).
# Exit codes come from the Python script: 0 done or nothing chosen, 1 file errors,
# 2 invalid input or manifest, 3 stopped before the first write.
[CmdletBinding()]
param(
    [switch]$Echt,
    [string]$Snapshot,
    [string]$TestTarget
)
$ErrorActionPreference = 'Stop'
# UTF-8 out, so the Python bytes reach the caller unchanged.
try { [Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false) } catch { }

$here = $PSScriptRoot
if (-not $here) { $here = Split-Path -Parent $MyInvocation.MyCommand.Path }
$pyScript = Join-Path $here 'locaidash_restore.py'
$cfgPath = Join-Path $here 'backup.config.json'

# Wrapper's own errors: never close before the user could read the message.
function Stop-WithError {
    param([string]$Message, [int]$Code)
    Write-Output $Message
    if (-not [Console]::IsInputRedirected) {
        try { Read-Host 'Press Enter to close' | Out-Null } catch { }
    }
    exit $Code
}

if (-not (Test-Path -LiteralPath $pyScript -PathType Leaf)) {
    Stop-WithError 'restore.ps1: locaidash_restore.py not found next to this script.' 2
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
                Stop-WithError ('restore.ps1: python_exe from backup.config.json not found: ' + $pyExe) 2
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
    Stop-WithError 'restore.ps1: no real Python found. Set python_exe in backup.config.json or install Python 3.10+.' 2
}

# The options belong to the "restore" subcommand, so they come after it.
$pyArgs = @('-X', 'utf8', '-u', '-I', $pyScript, 'restore')
if ($Snapshot) { $pyArgs += @('--snapshot', $Snapshot) }
if ($TestTarget) { $pyArgs += @('--test-target', $TestTarget) }
if ($Echt) { $pyArgs += '--echt' }
& $py @pyArgs
exit $LASTEXITCODE