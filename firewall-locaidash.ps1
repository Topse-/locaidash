# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 Topse-
# This program is free software under the GNU Affero General Public License v3 (see LICENSE); WITHOUT ANY WARRANTY.
# Firewall rule for locAIdash. MUST be run as Administrator. Not run automatically.
# Inbound TCP <port from config.json>, profile "Private" only, remote addresses from config.json
# (non-loopback entries of allowed_networks). Never forward this port on your router.
$ErrorActionPreference = 'Stop'
$Cfg = Get-Content (Join-Path $PSScriptRoot 'config.json') -Raw | ConvertFrom-Json
$Port = [int]$Cfg.port
$Remote = @($Cfg.allowed_networks | Where-Object { $_ -notmatch '^(127\.|::1)' })
if (-not $Remote) { throw "No LAN network in allowed_networks." }
$name = "locAIdash (LAN/VPN) TCP $Port"
if (Get-NetFirewallRule -DisplayName $name -ErrorAction SilentlyContinue) {
    Write-Host "Rule already exists: $name"
} else {
    New-NetFirewallRule -DisplayName $name -Direction Inbound -Action Allow -Protocol TCP -LocalPort $Port -Profile Private -RemoteAddress $Remote | Out-Null
    Write-Host "Rule created: $name"
}
Get-NetFirewallRule -DisplayName $name | ForEach-Object {
    $af = $_ | Get-NetFirewallAddressFilter
    "Profile=$($_.Profile) Action=$($_.Action) Remote=$($af.RemoteAddress -join ',')"
}
