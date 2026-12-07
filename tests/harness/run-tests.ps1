# Test harness for templates/opencode (OpenCode-Server-start.ps1 / -stop.ps1).
# Test harness for the template start/stop scripts; see README.md next to it.
# Secrets are checked as booleans only and never printed.
# ASCII only on purpose (Windows PowerShell 5.1 reads BOM-less scripts as ANSI).
$ErrorActionPreference = 'Stop'
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$repo = Split-Path -Parent (Split-Path -Parent $here)
$startScript = Join-Path $repo 'templates\opencode\OpenCode-Server-start.ps1'
$stopScript  = Join-Path $repo 'templates\opencode\OpenCode-Server-stop.ps1'
$work   = Join-Path $here 'work'
$instDir = Join-Path $work 'strata-instances'
if (Test-Path $work) { Remove-Item -Recurse -Force $work }   # own scratch dir from earlier runs
New-Item -ItemType Directory -Force $work | Out-Null
New-Item -ItemType Directory -Force $instDir | Out-Null
$fakeOc  = Join-Path $here 'fake-opencode-listen.cmd'
$dieOc   = Join-Path $here 'fake-die.cmd'
$neutral = Join-Path $here 'neutral-listen.py'
$fakeStr = Join-Path $here 'fake-strata.py'
$pwFile  = Join-Path $work 'opencode-server.pw'
$pidFile = Join-Path $work 'opencode-server.pid'
$logOut  = Join-Path $work 'opencode-server.log'
$logErr  = Join-Path $work 'opencode-server.err.log'
$fakeOut = Join-Path $work 'fake-env.txt'
$script:Results = @()
$script:Launched = @()
$script:TestPorts = @()

function Add-Res([string]$name, [bool]$ok, [string]$detail) {
    $tag = 'FAIL'; if ($ok) { $tag = 'PASS' }
    $script:Results += [pscustomobject]@{ Name = $name; Ok = $ok }
    Write-Host ($tag + '  ' + $name + '  ' + $detail)
}
function Get-FreePort([int]$from) {
    for ($p = $from; $p -lt ($from + 60); $p++) {
        if (-not @(Get-NetTCPConnection -LocalPort $p -State Listen -ErrorAction SilentlyContinue)) { return $p }
    }
    throw 'no free port found'
}
function Write-Config([string]$path, [int]$port, [string]$exe, [bool]$strata) {
    $exeJ = $exe.Replace('\', '/')
    $dirJ = $instDir.Replace('\', '/')
    $json = '{' +
        '"port": ' + $port + ',' +
        '"bind": "127.0.0.1",' +
        '"project_dir": "",' +
        '"password_file": "opencode-server.pw",' +
        '"strata_pickup": ' + $(if ($strata) { 'true' } else { 'false' }) + ',' +
        '"strata_instances_dir": "' + $dirJ + '",' +
        '"opencode_exe": "' + $exeJ + '",' +
        '"timeout_sec": 10' + '}'
    [IO.File]::WriteAllText($path, $json, (New-Object Text.UTF8Encoding($false)))
}
function Invoke-Oc([string]$script, [string[]]$argv) {
    $outFile = Join-Path $work ('run-' + [guid]::NewGuid().ToString('N') + '.txt')
    $errFile = $outFile + '.err'
    # No pipes at all: '*>' and stream redirection wait for an EOF that never
    # comes while the fake server (a grandchild) holds the inherited handle.
    # cmd does the redirection into files, and plain .NET gives a readable
    # ExitCode (Start-Process -PassThru always reports null on this PS 5.1).
    $argLine = 'powershell.exe -NoProfile -ExecutionPolicy Bypass -File "' + $script + '"'
    foreach ($a in $argv) { $argLine += ' "' + $a + '"' }
    $psi = New-Object System.Diagnostics.ProcessStartInfo
    $psi.FileName = $env:ComSpec
    $psi.Arguments = '/c ' + $argLine + ' >"' + $outFile + '" 2>"' + $errFile + '"'
    $psi.UseShellExecute = $false
    $psi.CreateNoWindow = $true
    $pr = New-Object System.Diagnostics.Process
    $pr.StartInfo = $psi
    $null = $pr.Start()
    $null = $pr.WaitForExit()
    $code = $pr.ExitCode
    $pr.Dispose()
    # Let lingering handles settle, then read with full sharing so a leftover
    # write handle (the fake server) cannot block the read.
    $prev = -1
    for ($i = 0; $i -lt 20; $i++) {
        $len = 0
        if ((Test-Path -LiteralPath $outFile) -and (Test-Path -LiteralPath $errFile)) {
            $len = (Get-Item -LiteralPath $outFile).Length + (Get-Item -LiteralPath $errFile).Length
        }
        if ($i -ge 2 -and $len -eq $prev) { break }
        $prev = $len
        Start-Sleep -Milliseconds 150
    }
    $text = ''
    foreach ($f in @($outFile, $errFile)) {
        if (Test-Path -LiteralPath $f) {
            try {
                $fs = [IO.File]::Open($f, 'Open', 'Read', 'ReadWrite')
                $sr = New-Object IO.StreamReader($fs)
                $text += $sr.ReadToEnd()
                $sr.Close()
            } catch { $text += '<lock>' }
        }
    }
    return [pscustomobject]@{ Code = $code; Text = $text }
}
function Wait-Listener([int]$port, [int]$timeoutSec) {
    $end = (Get-Date).AddSeconds($timeoutSec)
    while ((Get-Date) -lt $end) {
        if (@(Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue).Count -gt 0) { return $true }
        Start-Sleep -Milliseconds 300
    }
    return $false
}
function Stop-AllFakes {
    foreach ($pr in $script:Launched) {
        if ($pr -and -not $pr.HasExited) { & taskkill.exe /PID $pr.Id /T /F 2>&1 | Out-Null }
    }
    $script:Launched = @()
}

try {
    # ------------------------------------------------ A: start fake, check env presence, stop
    $portA = Get-FreePort 4600
    $script:TestPorts += $portA
    $cfgA = Join-Path $work 'config-a.json'
    Write-Config $cfgA $portA $fakeOc $false
    $env:FAKE_OUT = $fakeOut
    $r = Invoke-Oc $startScript @('-ToolsDir', $work, '-ConfigFile', $cfgA)
    $fakeTxt = ''
    if (Test-Path -LiteralPath $fakeOut) { $fakeTxt = [IO.File]::ReadAllText($fakeOut) }
    $ok = ($r.Code -eq 0) -and (Test-Path -LiteralPath $pidFile) -and
          (Wait-Listener $portA 5) -and ($fakeTxt -match 'OPENCODE_PASSWORD=present') -and
          ($fakeTxt -match 'OPENCODE_SERVER_PASSWORD=present') -and ($fakeTxt -match 'argv=serve --hostname 127\.0\.0\.1 --port')
    Add-Res 'A start (fake listens)' $ok ('exit=' + $r.Code)
    $pwContent = ''
    if (Test-Path -LiteralPath $pwFile) { $pwContent = ([IO.File]::ReadAllText($pwFile)).Trim() }
    $leakPw = ($pwContent.Length -ge 16) -and $r.Text.Contains($pwContent)
    Add-Res 'A password not in stdout' (-not $leakPw) ''
    $r = Invoke-Oc $stopScript @('-ToolsDir', $work, '-ConfigFile', $cfgA)
    Start-Sleep -Milliseconds 800
    $ok = ($r.Code -eq 0) -and (-not @(Get-NetTCPConnection -LocalPort $portA -State Listen -ErrorAction SilentlyContinue)) -and (-not (Test-Path -LiteralPath $pidFile))
    Add-Res 'A stop (fake gone)' $ok ('exit=' + $r.Code)

    # ------------------------------------------------ B: second start says "already runs"
    $portB = Get-FreePort 4650
    $script:TestPorts += $portB
    $cfgB = Join-Path $work 'config-b.json'
    Write-Config $cfgB $portB $fakeOc $false
    Remove-Item -LiteralPath $fakeOut -ErrorAction SilentlyContinue
    $r1 = Invoke-Oc $startScript @('-ToolsDir', $work, '-ConfigFile', $cfgB)
    $r2 = Invoke-Oc $startScript @('-ToolsDir', $work, '-ConfigFile', $cfgB)
    $ok = ($r1.Code -eq 0) -and ($r2.Code -eq 0) -and ($r2.Text -match 'already runs')
    Add-Res 'B second start' $ok ('exit1=' + $r1.Code + ' exit2=' + $r2.Code)
    $r = Invoke-Oc $stopScript @('-ToolsDir', $work, '-ConfigFile', $cfgB)
    Start-Sleep -Milliseconds 800
    Add-Res 'B stop' ($r.Code -eq 0) ('exit=' + $r.Code)

    # ------------------------------------------------ C: fake dies early -> exit 5
    $portC = Get-FreePort 4700
    $script:TestPorts += $portC
    $cfgC = Join-Path $work 'config-c.json'
    Write-Config $cfgC $portC $dieOc $false
    $r = Invoke-Oc $startScript @('-ToolsDir', $work, '-ConfigFile', $cfgC)
    $ok = ($r.Code -eq 5) -and (-not (Test-Path -LiteralPath $pidFile)) -and ($r.Text -match 'exited early')
    Add-Res 'C early exit' $ok ('exit=' + $r.Code)

    # ------------------------------------------------ D: opencode_exe missing -> exit 3
    $portD = Get-FreePort 4750
    $script:TestPorts += $portD
    $cfgD = Join-Path $work 'config-d.json'
    Write-Config $cfgD $portD (Join-Path $work 'nope-missing-opencode.exe') $false
    $r = Invoke-Oc $startScript @('-ToolsDir', $work, '-ConfigFile', $cfgD)
    $ok = ($r.Code -eq 3) -and ($r.Text -match 'opencode_exe does not exist')
    Add-Res 'D missing exe' $ok ('exit=' + $r.Code)

    # ------------------------------------------------ E: foreign program on the port -> start 2, stop 4
    $portE = Get-FreePort 4800
    $script:TestPorts += $portE
    $cfgE = Join-Path $work 'config-e.json'
    Write-Config $cfgE $portE $fakeOc $false
    $np = Start-Process -FilePath 'py' -ArgumentList @('-3', $neutral, '--hostname', '127.0.0.1', '--port', "$portE") -WindowStyle Hidden -PassThru
    $script:Launched += $np
    $null = Wait-Listener $portE 15
    $r = Invoke-Oc $startScript @('-ToolsDir', $work, '-ConfigFile', $cfgE)
    $okStart = ($r.Code -eq 2) -and ($r.Text -match 'already used by another program')
    Add-Res 'E start refuses foreign' $okStart ('exit=' + $r.Code)
    $r = Invoke-Oc $stopScript @('-ToolsDir', $work, '-ConfigFile', $cfgE, '-Port', "$portE")
    $okStop = ($r.Code -eq 4) -and ($r.Text -match 'does not look like OpenCode')
    Add-Res 'E stop refuses foreign' $okStop ('exit=' + $r.Code)
    $null = @(Get-NetTCPConnection -LocalPort $portE -State Listen -ErrorAction SilentlyContinue)
    Add-Res 'E foreign still alive' (@(Get-NetTCPConnection -LocalPort $portE -State Listen -ErrorAction SilentlyContinue).Count -gt 0) ''

    # ------------------------------------------------ F: Strata key pick-up + leak checks
    $portF = Get-FreePort 4850
    $portS = Get-FreePort 4900
    $script:TestPorts += $portF
    $script:TestPorts += $portS
    $cfgF = Join-Path $work 'config-f.json'
    Write-Config $cfgF $portF $fakeOc $true
    $fakeKey = 'fake-test-key-0123456789abcdefgh'
    $instFile = Join-Path $instDir 'instance-test.json'
    $instJson = '{"port": ' + $portS + ', "api_key": "' + $fakeKey + '"}'
    [IO.File]::WriteAllText($instFile, $instJson, (New-Object Text.UTF8Encoding($false)))
    $sp = Start-Process -FilePath 'py' -ArgumentList @('-3', $fakeStr, "$portS") -WindowStyle Hidden -PassThru
    $script:Launched += $sp
    $null = Wait-Listener $portS 15
    Remove-Item -LiteralPath $fakeOut -ErrorAction SilentlyContinue
    $r = Invoke-Oc $startScript @('-ToolsDir', $work, '-ConfigFile', $cfgF)
    $fakeTxt = ''
    if (Test-Path -LiteralPath $fakeOut) { $fakeTxt = [IO.File]::ReadAllText($fakeOut) }
    $ok = ($r.Code -eq 0) -and ($r.Text -match 'key picked up, not shown') -and ($r.Text -match 'loaded model: fake-model')
    Add-Res 'F start with Strata' $ok ('exit=' + $r.Code)
    Add-Res 'F env: key present' ($fakeTxt -match 'STRATA_API_KEY=present') ''
    Add-Res 'F env: base url' ($fakeTxt -match ('STRATA_BASE_URL=http://127\.0\.0\.1:' + $portS + '/v1')) ''
    Add-Res 'F env: model' ($fakeTxt -match 'OPENCODE_MODEL=strata/fake-model') ''
    # leak checks: fake key / password must not appear in stdout or logs (names only, never content)
    $allText = $r.Text
    foreach ($f in @($logOut, $logErr)) { if (Test-Path -LiteralPath $f) { $allText += [IO.File]::ReadAllText($f) } }
    Add-Res 'F no fake key in output/logs' (-not $allText.Contains($fakeKey)) ''
    $pwContent = ''
    if (Test-Path -LiteralPath $pwFile) { $pwContent = ([IO.File]::ReadAllText($pwFile)).Trim() }
    Add-Res 'F no password in output/logs' ((-not $allText.Contains($pwContent)) -or ($pwContent.Length -lt 16)) ''
    $r = Invoke-Oc $stopScript @('-ToolsDir', $work, '-ConfigFile', $cfgF)
    Start-Sleep -Milliseconds 800
    Add-Res 'F stop' ($r.Code -eq 0) ('exit=' + $r.Code)

    # ------------------------------------------------ G: stop when nothing runs -> exit 0
    $r = Invoke-Oc $stopScript @('-ToolsDir', $work, '-ConfigFile', $cfgA)
    Add-Res 'G stop idle' ($r.Code -eq 0) ('exit=' + $r.Code)
}
finally {
    Stop-AllFakes
    $env:FAKE_OUT = $null
    Start-Sleep -Milliseconds 500
    # port check: no test port may still have a listener
    $left = 0
    foreach ($p in $script:TestPorts) {
        if (@(Get-NetTCPConnection -LocalPort $p -State Listen -ErrorAction SilentlyContinue).Count -gt 0) { $left++ }
    }
    Write-Host ('listeners left on test ports: ' + $left)
    $failed = @($script:Results | Where-Object { -not $_.Ok })
    Write-Host ('-- ' + ($script:Results.Count - $failed.Count) + '/' + $script:Results.Count + ' checks passed')
    if ($failed.Count -gt 0) { exit 1 }
    exit 0
}