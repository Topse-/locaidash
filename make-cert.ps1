# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 Topse-
# This program is free software under the GNU Affero General Public License v3 (see LICENSE); WITHOUT ANY WARRANTY.
# Creates a small private CA plus a TLS server certificate for locAIdash (home network).
# - CA (10 years): install locaidash-cert.crt once on your phones/PCs so browsers trust locAIdash.
# - Server certificate (825 days, SANs from config.json): can be renewed with -Renew without touching the phones.
# Output goes to the folder of tls.cert in config.json (default data\tls\, git-ignored). The private keys never leave this PC.
# Needs openssl (Git for Windows ships one). Run:  powershell -ExecutionPolicy Bypass -File .\make-cert.ps1 [-Renew]
param([switch]$Renew, [string]$DesktopCopy = [Environment]::GetFolderPath('Desktop'))
$ErrorActionPreference = 'Stop'
$env:MSYS_NO_PATHCONV = '1'   # Git's openssl must not rewrite /CN=... as a path
$Root = $PSScriptRoot
$Cfg = Get-Content (Join-Path $Root 'config.json') -Raw | ConvertFrom-Json
function Resolve-Rel($p) { if ([IO.Path]::IsPathRooted($p)) { $p } else { Join-Path $Root $p } }
$Crt = Resolve-Rel $(if ($Cfg.tls.cert) { $Cfg.tls.cert } else { 'data/tls/locaidash.crt' })
$Key = Resolve-Rel $(if ($Cfg.tls.key) { $Cfg.tls.key } else { 'data/tls/locaidash.key' })
$Dir = Split-Path $Crt
$CaCrt = Join-Path $Dir 'locaidash-ca.crt'; $CaKey = Join-Path $Dir 'locaidash-ca.key'
$ssl = (Get-Command openssl -ErrorAction SilentlyContinue).Source
if (-not $ssl -and (Test-Path 'C:\Program Files\Git\usr\bin\openssl.exe')) { $ssl = 'C:\Program Files\Git\usr\bin\openssl.exe' }
if (-not $ssl) { throw 'openssl not found (install Git for Windows or put openssl in PATH).' }
New-Item -ItemType Directory -Force $Dir | Out-Null

# SANs: allowed_hosts + tls.extra_san + this PC + localhost
$names = @($Cfg.allowed_hosts) + @($Cfg.tls.extra_san) + @($env:COMPUTERNAME, 'localhost', '127.0.0.1', '::1') | Where-Object { $_ } | ForEach-Object { $_.ToString().Trim() } | Select-Object -Unique
$san = foreach ($n in $names) { $ip = $null; if ([System.Net.IPAddress]::TryParse($n, [ref]$ip)) { "IP:$n" } else { "DNS:$n" } }
$sanLine = 'subjectAltName=' + ($san -join ',')

function Run-Ssl { param([string[]]$a) $old = $ErrorActionPreference; $ErrorActionPreference = 'Continue'; & $ssl @a 2>$null | Out-Null; $code = $LASTEXITCODE; $ErrorActionPreference = $old; if ($code -ne 0) { throw "openssl failed: $($a[0]) $($a[1])" } }

if (-not (Test-Path $CaCrt) -or -not (Test-Path $CaKey)) {
    Run-Ssl @('req','-x509','-newkey','rsa:3072','-nodes','-keyout',$CaKey,'-out',$CaCrt,'-days','3650','-sha256',
              '-subj',"/CN=locAIdash Local CA ($env:COMPUTERNAME)/O=locAIdash",
              '-addext','basicConstraints=critical,CA:TRUE,pathlen:0','-addext','keyUsage=critical,keyCertSign,cRLSign')
    Write-Host "CA created: $CaCrt"
} else { Write-Host "CA exists: $CaCrt" }

if ((Test-Path $Crt) -and (Test-Path $Key) -and -not $Renew) {
    Write-Host "Server certificate exists (use -Renew to create a new one): $Crt"
} else {
    $tmpCsr = Join-Path $Dir 'leaf.csr'; $tmpExt = Join-Path $Dir 'leaf.ext'; $tmpLeaf = Join-Path $Dir 'leaf.crt'
    Set-Content -Path $tmpExt -Encoding ascii -Value @($sanLine, 'basicConstraints=critical,CA:FALSE', 'keyUsage=critical,digitalSignature,keyEncipherment', 'extendedKeyUsage=serverAuth')
    Run-Ssl @('req','-newkey','rsa:2048','-nodes','-keyout',$Key,'-out',$tmpCsr,'-sha256','-subj','/CN=locAIdash/O=locAIdash')
    Run-Ssl @('x509','-req','-in',$tmpCsr,'-CA',$CaCrt,'-CAkey',$CaKey,'-CAcreateserial','-out',$tmpLeaf,'-days','825','-sha256','-extfile',$tmpExt)
    Get-Content $tmpLeaf, $CaCrt | Set-Content -Path $Crt -Encoding ascii
    Remove-Item $tmpCsr, $tmpExt, $tmpLeaf -ErrorAction SilentlyContinue
    Write-Host "Server certificate created: $Crt"
}
Write-Host ("SANs: " + (($san) -join ', '))

# Only the current user may read the keys
& icacls $Dir /inheritance:r /grant:r "$($env:USERNAME):(OI)(CI)F" | Out-Null

# Public CA certificate (no key) for the phone
if ($DesktopCopy -and (Test-Path $DesktopCopy)) {
    Copy-Item $CaCrt (Join-Path $DesktopCopy 'locaidash-cert.crt') -Force
    Write-Host "Public certificate copied to: $(Join-Path $DesktopCopy 'locaidash-cert.crt')"
}
$fp = (& $ssl x509 -in $CaCrt -noout -fingerprint -sha256 2>$null)
Write-Host "CA $fp"
Write-Host ("Server certificate valid until: " + ((& $ssl x509 -in $Crt -noout -enddate 2>$null) -replace 'notAfter=',''))
