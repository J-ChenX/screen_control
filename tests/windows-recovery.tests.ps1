# Stand-alone Windows PowerShell 5.1 tests. No device probes, process launches or service operations.
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot '..\deploy\network\windows-recovery.ps1')
$count = 0
function Assert-Equal($Actual, $Expected, $Label) {
    if ($Actual -cne $Expected) { throw "$Label expected $Expected but received $Actual" }
    $script:count++
}
function Assert-Rejected([scriptblock]$Code, [string]$Label) {
    try { & $Code | Out-Null } catch { $script:count++; return }
    throw "$Label was not rejected."
}

$testBase = [IO.Path]::GetFullPath([IO.Path]::GetTempPath())
$Root = Join-Path $testBase ('scn-test-' + [guid]::NewGuid().ToString('N'))
$null = New-Item -ItemType Directory -Path $Root
$Record = Join-Path $Root 'restart.json'
$registryFile = Join-Path $Root 'nodes.json'
$oldRoute = $env:SSH_CONNECTION
$fixture = @{
    version = 1
    windows = @{ id = 'winA'; ip = '100.64.0.1' }
    portal = @{ id = 'serverA'; ip = '100.64.0.2' }
    via = @{ id = 'viaA'; ip = '100.64.0.3' }
}
$now = 1800000000
$ExpectedPid = 80
$ExpectedStart = $now - 7200
$Token = 'a' * 32
$Until = $now + 90
$runningPid = $ExpectedPid
$started = $ExpectedStart
$handshake = '0001-01-01T00:00:00Z'
$viaResult = 'ok'
$pathResult = 'ok'
$tsmpResult = 'timeout'
$webResult = 'timeout'
$resumed = $false
$busy = $false
$restartCount = 0
$startCount = 0
$failStop = $false
$failStart = $false
$svcState = 'Running'
$launched = ''
$runWorker = $true

# Replace every external side effect before exercising any production functions.
function Get-Epoch { $script:now }
function Get-ServiceInstance { @{servicePid=$script:runningPid; serviceStart=$script:started} }
function Get-PeerStatus($cfg) { @{ LastHandshake=$script:handshake } }
function Get-PingResult([string]$Ip, [bool]$Encrypted) {
    if ($Ip -eq $fixture.via.ip -and $Encrypted) { return $script:viaResult }
    if ($Ip -ne $fixture.portal.ip) { throw 'Unexpected probe target.' }
    if ($Encrypted) { return $script:tsmpResult }
    $script:pathResult
}
function Get-PortalResult { $script:webResult }
function Test-RecentResume { $script:resumed }
function Test-WorkInProgress { $script:busy }
function Invoke-CimMethod($ClassName, $MethodName, $Arguments) {
    if ($ClassName -ne 'Win32_Process' -or $MethodName -ne 'Create') { throw 'Unknown action.' }
    $script:launched = $Arguments.CommandLine
    if ($script:runWorker) { Invoke-LocalRecovery $cfg }
    @{ReturnValue=0; ProcessId=921}
}
function Start-Sleep { }
function Get-Service($Name) {
    if ($Name -cne 'Tailscale') { throw 'Wrong service.' }
    @{Status=$script:svcState}
}
function Start-Service($Name) {
    if ($Name -cne 'Tailscale') { throw 'Wrong service.' }
    $script:startCount++
    if ($script:failStart) { throw 'Synthetic start failure.' }
    $script:svcState = 'Running'
    $script:runningPid++
    $script:started = $script:now
}
function Restart-Service($Name) {
    if ($Name -cne 'Tailscale') { throw 'Wrong service.' }
    $script:restartCount++
    $script:svcState = 'Stopped'
    if ($script:failStop) { throw 'Simulated interruption after stop.' }
    Start-Service -Name $Name
}

try {
    $fixture | ConvertTo-Json | Set-Content -LiteralPath $registryFile -Encoding UTF8
    $cfg = Get-Registry
    $env:SSH_CONNECTION = '100.64.0.3 11111 100.64.0.1 22'
    Assert-MaintenanceRoute $cfg
    $env:SSH_CONNECTION = '100.64.0.2 11111 100.64.0.1 22'
    Assert-Rejected { Assert-MaintenanceRoute $cfg } 'wrong hop'
    $bad = $fixture | ConvertTo-Json | ConvertFrom-Json
    $bad.portal.ip = '127.0.0.1'
    $bad | ConvertTo-Json | Set-Content -LiteralPath $registryFile -Encoding UTF8
    Assert-Rejected { Get-Registry } 'wrong network'
    $bad.portal.ip = $fixture.windows.ip
    $bad | ConvertTo-Json | Set-Content -LiteralPath $registryFile -Encoding UTF8
    Assert-Rejected { Get-Registry } 'duplicate address'
    $testIp = $fixture.portal.ip
    Assert-Equal (Read-PingResult $testIp 1 'ping "100.64.0.2" timed out' 'no reply') 'timeout' 'timeout'
    Assert-Equal (Read-PingResult $testIp 1 'ping "100.64.0.2" timed out' 'bad flag') 'unknown' 'command error'
    Assert-Equal (Read-PingResult $testIp 1 '' 'no reply') 'unknown' 'empty response'
    Assert-Equal (Read-PingResult $testIp 0 'pong from host (100.64.0.2, 123) via TSMP in 5ms' '') 'ok' 'good TSMP'
    Assert-Equal (Read-PingResult $testIp 0 'pong from host (100.64.0.20) via TSMP in 5ms' '') 'unknown' 'wrong peer'
    Assert-Equal (Get-Assessment $cfg).result 'stalled' 'stalled signature'
    $tsmpResult = 'ok'
    Assert-Equal (Get-Assessment $cfg).result 'unconfirmed' 'web-only failure'
    $webResult = 'ok'
    Assert-Equal (Get-Assessment $cfg).result 'healthy' 'fully healthy'
    $tsmpResult = 'timeout'
    Assert-Equal (Get-Assessment $cfg).result 'web-reachable' 'web still available'
    $webResult = 'unknown'
    Assert-Equal (Get-Assessment $cfg).result 'unconfirmed' 'refused, HTTP error or proxy'
    $webResult = 'timeout'
    $pathResult = 'unknown'
    Assert-Equal (Get-Assessment $cfg).result 'unconfirmed' 'no DISCO'
    $pathResult = 'ok'
    $viaResult = 'timeout'
    Assert-Equal (Get-Assessment $cfg).result 'unconfirmed' 'general network failure'
    $viaResult = 'ok'
    $resumed = $true
    Assert-Equal (Get-Assessment $cfg).result 'recent' 'wake grace'
    $resumed = $false
    $handshake = [DateTimeOffset]::FromUnixTimeSeconds($now - 55).ToString('o')
    Assert-Equal (Get-Assessment $cfg).result 'recent' 'fresh handshake'
    $handshake = '0001-01-01T00:00:00Z'
    $busy = $true
    Assert-Equal (Get-Assessment $cfg).result 'busy' 'active work'
    Assert-Rejected { Invoke-LocalRecovery $cfg } 'no request'
    Write-Intent $false
    Assert-Rejected { Write-Intent $false } 'unconsumed intent'
    $Token = 'd' * 32
    Assert-Rejected { Invoke-LocalRecovery $cfg } 'wrong token'
    $Token = 'a' * 32
    $started = $now - 5
    Assert-Rejected { Invoke-LocalRecovery $cfg } 'changed service'
    $started = $ExpectedStart
    $now += 95
    Assert-Rejected { Invoke-LocalRecovery $cfg } 'expired'
    $Until = $now + 96
    Assert-Rejected { Write-Intent $false } 'invalid future expiry'
    $Until = $now + 80
    $held = [IO.File]::Open((Join-Path $Root 'worker.lock'), 'OpenOrCreate', 'ReadWrite', 'None')
    try { Assert-Rejected { Write-Intent $false } 'overlap' } finally { $held.Dispose() }
    Write-Intent $false
    Invoke-LocalRecovery $cfg
    Assert-Equal $restartCount 0 'busy never restarted'
    Assert-Rejected { Write-Intent $false } 'consumed ticket'
    $busy = $false
    $Token = 'e' * 32
    Write-Intent $true
    Assert-Rejected { Invoke-LocalRecovery $cfg } 'validation never restarts on outage'
    $tsmpResult = 'ok'
    $webResult = 'ok'
    Start-LocalRecovery
    Assert-Equal $restartCount 0 'validation only'
    Assert-Equal (Test-Path -LiteralPath $Record) $false 'no early reservation'
    $Token = 'f' * 32
    $tsmpResult = 'timeout'
    $webResult = 'timeout'
    Write-Intent $false
    $runWorker = $false
    Assert-Rejected { Start-LocalRecovery } 'PID without local acknowledgement'
    $runWorker = $true
    Start-LocalRecovery
    Assert-Equal ($launched -like '*windows-recovery.ps1" -Action Apply -Token *') $true 'fixed local worker'
    Assert-Equal ($launched.Contains('-ExpectedPid')) $false 'only token crosses process boundary'
    Assert-Equal $restartCount 1 'one restart'
    Assert-Equal (Get-LastRestart).result 'started' 'success record'
    Assert-Rejected { Invoke-LocalRecovery $cfg } 'same instance replay'
    $ExpectedPid = $runningPid
    $ExpectedStart = $started
    $now += 601
    $Until = $now + 80
    $Token = 'b' * 32
    Write-Intent $false
    Invoke-LocalRecovery $cfg
    Assert-Equal $restartCount 1 'local cooldown'
    $now += 43200
    $Until = $now + 80
    $failStop = $true
    Write-Intent $false
    Invoke-LocalRecovery $cfg
    Assert-Equal $restartCount 2 'stop interrupted'
    Assert-Equal $startCount 2 'start-only rescue'
    Assert-Equal (Get-LastRestart).result 'started' 'start-only recovery recorded'
    $ExpectedPid = $runningPid
    $ExpectedStart = $started
    $now += 43201
    $Until = $now + 80
    $Token = 'c' * 32
    $failStart = $true
    Write-Intent $false
    Invoke-LocalRecovery $cfg
    Assert-Equal $restartCount 3 'no retry of restart'
    Assert-Equal $startCount 6 'bounded local start attempts'
    Assert-Equal (Get-LastRestart).result 'failed' 'failed start recorded'
    Set-Content -LiteralPath $Record -Value 'invalid' -Encoding ASCII
    $Token = '7' * 32
    Write-Intent $false
    Assert-Rejected { Invoke-LocalRecovery $cfg } 'corrupt state'
    Assert-Equal $restartCount 3 'corruption blocks restart'
    Write-Output "Passed $count Windows guard assertions (synthetic services only)."
} finally {
    $env:SSH_CONNECTION = $oldRoute
    if ([IO.Path]::GetDirectoryName([IO.Path]::GetFullPath($Root)).TrimEnd('\') -eq $testBase.TrimEnd('\') -and
        [IO.Path]::GetFileName($Root) -match '^scn-test-[a-f0-9]{32}$') {
        Remove-Item -LiteralPath $Root -Recurse -Force
    }
}
