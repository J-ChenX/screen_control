# Windows PowerShell 5.1. Install beside the private nodes.json in an administrator-owned directory.
[CmdletBinding()]
param(
    [ValidateSet('Probe','Request','Apply','Validate')][string]$Action = 'Probe',
    [ValidatePattern('^[a-f0-9]{32}$')][string]$Token,
    [int]$ExpectedPid,
    [long]$ExpectedStart,
    [long]$Until
)
Set-StrictMode -Version 3
$ErrorActionPreference = 'Stop'
$Root = $PSScriptRoot
$Ts = Join-Path $env:ProgramFiles 'Tailscale\tailscale.exe'
$Record = Join-Path $Root 'restart.json'
$Cooldown = 43200

function Get-Epoch {
    [DateTimeOffset]::UtcNow.ToUnixTimeSeconds()
}

function Get-Registry {
    $cfg = Get-Content -LiteralPath (Join-Path $Root 'nodes.json') -Raw -Encoding UTF8 | ConvertFrom-Json
    if ($cfg.version -ne 1) { throw 'Unknown registry.' }
    $nodes = @($cfg.windows, $cfg.portal, $cfg.via)
    foreach ($n in $nodes) {
        $ip = [ipaddress]::Parse($n.ip)
        $bytes = $ip.GetAddressBytes()
        if ($n.id -cnotmatch '^[a-zA-Z0-9]{1,128}$' -or $ip.ToString() -cne $n.ip -or
            $bytes.Length -ne 4 -or $bytes[0] -ne 100 -or $bytes[1] -lt 64 -or $bytes[1] -gt 127) {
            throw 'Invalid registered node.'
        }
    }
    if (@($nodes.ip | Sort-Object -Unique).Count -ne 3 -or @($nodes.id | Sort-Object -Unique).Count -ne 3) {
        throw 'Duplicate registered node.'
    }
    $cfg
}

function Assert-MaintenanceRoute($cfg) {
    $parts = $env:SSH_CONNECTION -split '\s+'
    if ($parts.Count -ne 4 -or $parts[0] -cne $cfg.via.ip -or
        $parts[2] -cne $cfg.windows.ip -or $parts[3] -ne '22') { throw 'Untrusted route.' }
}

function Get-ServiceInstance {
    $service = Get-CimInstance -ClassName Win32_Service -Filter "Name='Tailscale'"
    if ($service.State -ne 'Running' -or $service.StartMode -ne 'Auto' -or $service.ProcessId -le 0) {
        throw 'Service is not eligible.'
    }
    $running = Get-Process -Id $service.ProcessId
    if ($running.ProcessName -ne 'tailscaled') { throw 'Unexpected service process.' }
    @{ servicePid = [int]$service.ProcessId; serviceStart = ([DateTimeOffset]$running.StartTime).ToUnixTimeSeconds() }
}

function Get-PeerStatus($cfg) {
    $json = & $Ts status --json
    if ($LASTEXITCODE -ne 0) { throw 'Local daemon unavailable.' }
    $s = $json | ConvertFrom-Json
    if ($s.BackendState -ne 'Running' -or $s.Self.Online -ne $true -or
        $s.Self.ID -cne $cfg.windows.id -or $cfg.windows.ip -notin $s.Self.TailscaleIPs) {
        throw 'Unexpected local node.'
    }
    foreach ($node in @($cfg.portal, $cfg.via)) {
        $matchesForNode = @($s.Peer.PSObject.Properties.Value | Where-Object {
            $_.ID -ceq $node.id -or $node.ip -in $_.TailscaleIPs
        })
        if ($matchesForNode.Count -ne 1) { throw 'Unexpected peer count.' }
        $peer = $matchesForNode[0]
        if ($peer.ID -cne $node.id -or $node.ip -notin $peer.TailscaleIPs -or $peer.Online -ne $true -or
            ($peer.PSObject.Properties['Expired'] -and $peer.Expired)) { throw 'Unexpected or offline peer.' }
        if ($node.id -ceq $cfg.portal.id) { $portal = $peer }
    }
    $portal
}

function Read-PingResult([string]$Ip, [int]$ExitCode, [string]$Text, [string]$Diagnostic) {
    $line = $Text.Trim()
    $address = [regex]::Escape($Ip)
    if ($ExitCode -eq 0 -and $line -cmatch ("^pong from .+ \(" + $address + "(, \d+)?\) via .+ in .+$")) {
        return 'ok'
    }
    if ($ExitCode -eq 1 -and $line -ceq ('ping "' + $Ip + '" timed out') -and
        $Diagnostic.Trim() -cin @('', 'no reply')) { return 'timeout' }
    return 'unknown'
}

function Get-PingResult([string]$Ip, [bool]$Encrypted) {
    $info = [Diagnostics.ProcessStartInfo]::new()
    $info.FileName = $Ts
    $info.UseShellExecute = $false
    $info.CreateNoWindow = $true
    $info.RedirectStandardOutput = $true
    $info.RedirectStandardError = $true
    $info.Arguments = 'ping --c=1 --timeout=5s '
    if ($Encrypted) { $info.Arguments += '--tsmp ' }
    $info.Arguments += $Ip
    $proc = [Diagnostics.Process]::Start($info)
    try {
        $stdout = $proc.StandardOutput.ReadToEndAsync()
        $stderr = $proc.StandardError.ReadToEndAsync()
        if (-not $proc.WaitForExit(8000)) {
            $proc.Kill()
            return 'unknown'
        }
        Read-PingResult $Ip $proc.ExitCode $stdout.Result $stderr.Result
    } finally { $proc.Dispose() }
}

function Get-PortalResult([string]$Ip) {
    # Distinguish a TCP connect timeout from refusal, a slow web app, HTTP errors, proxy and DNS.
    $client = [Net.Sockets.TcpClient]::new()
    try {
        $connection = $client.ConnectAsync([ipaddress]::Parse($Ip), 8445)
        if (-not $connection.Wait(4000)) { return 'timeout' }
        if (-not $client.Connected) { return 'unknown' }
    } catch { return 'unknown' } finally { $client.Dispose() }
    $request = [Net.HttpWebRequest]::Create("http://" + $Ip + ":8445/")
    $request.Proxy = $null
    $request.AllowAutoRedirect = $false
    $request.Timeout = 5000
    try {
        $response = $request.GetResponse()
        try {
            if ([int]$response.StatusCode -eq 200 -and $response.ContentType -like 'text/html*') { return 'ok' }
        } finally { $response.Dispose() }
    } catch { return 'unknown' }
    'unknown'
}

function Test-RecentResume {
    $query = "*[System[TimeCreated[timediff(@SystemTime) <= 600000] and " +
             "((Provider[@Name='Microsoft-Windows-Power-Troubleshooter'] and EventID=1) or " +
             "(Provider[@Name='Microsoft-Windows-Kernel-Power'] and (EventID=107 or EventID=507)))]]"
    $filter = [Diagnostics.Eventing.Reader.EventLogQuery]::new('System', 'LogName', $query)
    $reader = [Diagnostics.Eventing.Reader.EventLogReader]::new($filter)
    try {
        $event = $reader.ReadEvent()
        if ($null -ne $event) { $event.Dispose(); return $true }
        return $false
    } finally { $reader.Dispose() }
}

function Test-WorkInProgress($cfg) {
    $names = @(Get-Process | Select-Object -ExpandProperty ProcessName)
    foreach ($name in @('rclone', 'scp', 'sftp', 'sftp-server', 'screen-control-direct')) {
        if ($name -in $names) { return $true }
    }
    $connections = @(Get-NetTCPConnection | Where-Object {
        $_.State -eq 'Established' -and ($_.LocalPort -eq 3389 -or $_.RemotePort -eq 3389)
    })
    if ($connections.Count -gt 0) { return $true }
    if ('screen-control-next' -in $names) {
        $request = [Net.HttpWebRequest]::Create('http://' + $cfg.windows.ip + ':18445/status')
        $request.Proxy = $null
        $request.AllowAutoRedirect = $false
        $request.Timeout = 3000
        $response = $request.GetResponse()
        try {
            $reader = [IO.StreamReader]::new($response.GetResponseStream())
            try { $status = $reader.ReadToEnd() | ConvertFrom-Json } finally { $reader.Dispose() }
            if ([int]$response.StatusCode -ne 200 -or $status.occupied -isnot [bool] -or $status.occupied) {
                return $true
            }
        } finally { $response.Dispose() }
    }
    return $false
}

function Get-LastRestart {
    if (-not (Test-Path -LiteralPath $Record)) { return @{ at = 0; token = ''; result = 'none' } }
    $last = Get-Content -LiteralPath $Record -Raw -Encoding UTF8 | ConvertFrom-Json
    if ($last.at -le 0 -or $last.token -cnotmatch '^[a-f0-9]{32}$' -or
        $last.result -notin @('reserved', 'started', 'failed')) { throw 'Invalid restart record.' }
    $last
}

function Get-Assessment($cfg) {
    $before = Get-ServiceInstance
    $null = Get-PeerStatus $cfg
    $last = Get-LastRestart
    $via = Get-PingResult $cfg.via.ip $true
    $disco = Get-PingResult $cfg.portal.ip $false
    $tsmp = Get-PingResult $cfg.portal.ip $true
    $web = Get-PortalResult $cfg.portal.ip
    $peer = Get-PeerStatus $cfg
    $after = Get-ServiceInstance
    if ($before.servicePid -ne $after.servicePid -or $before.serviceStart -ne $after.serviceStart) {
        throw 'Service changed while probing.'
    }
    $now = Get-Epoch
    $result = 'unconfirmed'
    if ($via -eq 'ok' -and $disco -eq 'ok') {
        if ($tsmp -eq 'ok' -and $web -eq 'ok') { $result = 'healthy' }
        if ($tsmp -eq 'timeout' -and $web -eq 'ok') { $result = 'web-reachable' }
        if ($tsmp -eq 'timeout' -and $web -eq 'timeout') {
            $handshake = ([DateTimeOffset]::Parse($peer.LastHandshake)).ToUnixTimeSeconds()
            if ($now - $last.at -lt $Cooldown) { $result = 'cooldown' }
            elseif ($now - $handshake -lt 600 -or $now - $after.serviceStart -lt 600 -or (Test-RecentResume)) {
                $result = 'recent'
            } elseif (Test-WorkInProgress $cfg) { $result = 'busy' }
            else { $result = 'stalled' }
        }
    }
    @{
        version = 1; nodes = @($cfg.windows.id, $cfg.portal.id, $cfg.via.id)
        result = $result; servicePid = $after.servicePid; serviceStart = $after.serviceStart
        lastToken = $last.token; lastResult = $last.result
    }
}

function Assert-Request($instance) {
    $now = Get-Epoch
    if ([string]::IsNullOrEmpty($Token) -or $Token -cnotmatch '^[a-f0-9]{32}$' -or $Until -le $now -or $Until -gt $now + 95 -or
        $ExpectedPid -le 0 -or $ExpectedStart -le 0 -or $instance.servicePid -ne $ExpectedPid -or
        $instance.serviceStart -ne $ExpectedStart -or $now - $ExpectedStart -lt 600) {
        throw 'Expired request or changed service.'
    }
}

function Save-Result([long]$At, [string]$Result) {
    $temporary = Join-Path $Root ('restart.' + $Token + '.tmp')
    $json = @{ token = $Token; at = $At; result = $Result } | ConvertTo-Json -Compress
    [IO.File]::WriteAllText($temporary, $json)
    if ([IO.File]::Exists($Record)) {
        [IO.File]::Replace($temporary, $Record, (Join-Path $Root 'restart.previous.json'))
    }
    else { [IO.File]::Move($temporary, $Record) }
}

function Restart-LocalTunnel {
    # Even if stopping breaks SSH or Restart-Service fails, keep local start-only recovery alive.
    try { Restart-Service -Name Tailscale -ErrorAction Stop } catch { }
    for ($attempt = 0; $attempt -lt 12; $attempt++) {
        $service = Get-Service -Name Tailscale
        if ($service.Status -eq 'Running') {
            $current = Get-ServiceInstance
            return ($current.servicePid -ne $ExpectedPid -and $current.serviceStart -gt $ExpectedStart)
        }
        if ($service.Status -eq 'Stopped' -and $attempt % 3 -eq 0) {
            try { Start-Service -Name Tailscale -ErrorAction Stop } catch { }
        }
        Start-Sleep -Seconds 5
    }
    return $false
}

function Open-WorkerLock {
    [IO.File]::Open((Join-Path $Root 'worker.lock'), 'OpenOrCreate', 'ReadWrite', 'None')
}

function Write-Intent([bool]$ValidateOnly) {
    $lock = Open-WorkerLock
    try {
        Assert-Request (Get-ServiceInstance)
        $request = Join-Path $Root 'request.json'
        if (Test-Path -LiteralPath $request) {
            $prior = Get-Content -LiteralPath $request -Raw -Encoding UTF8 | ConvertFrom-Json
            if ($prior.until -ge (Get-Epoch)) { throw 'Request already pending.' }
        }
        $accepted = Join-Path $Root 'accepted.json'
        if ((Test-Path -LiteralPath $accepted) -and
            (Get-Content -LiteralPath $accepted -Raw -Encoding UTF8 | ConvertFrom-Json).token -ceq $Token) {
            throw 'Request already consumed.'
        }
        $data = @{ token = $Token; servicePid = $ExpectedPid; serviceStart = $ExpectedStart
                   until = $Until; validateOnly = $ValidateOnly } | ConvertTo-Json -Compress
        [IO.File]::WriteAllText($request, $data)
    } finally { $lock.Dispose() }
}

function Accept-Intent {
    $request = Join-Path $Root 'request.json'
    $accepted = Join-Path $Root 'accepted.json'
    if ([IO.File]::Exists($accepted)) {
        [IO.File]::Replace($request, $accepted, (Join-Path $Root 'accepted.previous.json'))
    } else { [IO.File]::Move($request, $accepted) }
}

function Invoke-LocalRecovery($cfg) {
    $lock = Open-WorkerLock
    try {
        $request = Get-Content -LiteralPath (Join-Path $Root 'request.json') -Raw -Encoding UTF8 | ConvertFrom-Json
        if ($request.token -cne $Token -or $request.validateOnly -isnot [bool]) { throw 'Wrong local intent.' }
        $ExpectedPid = [int]$request.servicePid
        $ExpectedStart = [long]$request.serviceStart
        $Until = [long]$request.until
        Assert-Request (Get-ServiceInstance)
        if ($request.validateOnly) {
            if ((Get-Assessment $cfg).result -ne 'healthy') { throw 'Validation requires a healthy path.' }
            Accept-Intent
            return
        }
        $last = Get-LastRestart
        if ($last.token -ceq $Token -or (Get-Epoch) - $last.at -lt $Cooldown) { return }
        Accept-Intent
        $check = Get-Assessment $cfg
        if ($check.result -ne 'stalled') { return }
        Assert-Request (Get-ServiceInstance)
        $at = Get-Epoch
        Save-Result $at 'reserved'
        $outcome = 'failed'
        try {
            if (Restart-LocalTunnel) { $outcome = 'started' }
        } finally { Save-Result $at $outcome }
    } finally { $lock.Dispose() }
}

function Start-LocalRecovery {
    # Keep only the single-use reference on the command line. A PID does not prove the worker ran.
    $command = '"{0}\powershell.exe" -NoLogo -NoProfile -NonInteractive -WindowStyle Hidden -File "{1}"' -f $PSHOME, $PSCommandPath
    $command += ' -Action Apply -Token ' + $Token
    $job = Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{
        CommandLine = $command; CurrentDirectory = $Root
    }
    if ($job.ReturnValue -ne 0 -or $job.ProcessId -le 0) { throw 'Unable to start local worker.' }
    $accepted = Join-Path $Root 'accepted.json'
    for ($i = 0; $i -lt 48; $i++) {
        if ((Test-Path -LiteralPath $accepted) -and
            (Get-Content -LiteralPath $accepted -Raw -Encoding UTF8 | ConvertFrom-Json).token -ceq $Token) {
            return
        }
        Start-Sleep -Milliseconds 250
    }
    throw 'No local acknowledgement.'
}

function Invoke-Guard {
    $principal = [Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()
    if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
        throw 'Administrator maintenance account required.'
    }
    $cfg = Get-Registry
    if ($Action -eq 'Apply') {
        Invoke-LocalRecovery $cfg
        return
    }
    Assert-MaintenanceRoute $cfg
    if ($Action -eq 'Probe') {
        $report = Get-Assessment $cfg
        $report.route = $true
        $report | ConvertTo-Json -Compress
        return
    }
    $validateOnly = $Action -eq 'Validate'
    if ($validateOnly) {
        $instance = Get-ServiceInstance
        $Token = [guid]::NewGuid().ToString('N')
        $ExpectedPid = $instance.servicePid
        $ExpectedStart = $instance.serviceStart
        $Until = (Get-Epoch) + 90
    }
    $null = Get-PeerStatus $cfg
    Write-Intent $validateOnly
    Start-LocalRecovery
    if ($validateOnly) {
        @{ version = 1; validated = $true } | ConvertTo-Json -Compress
        return
    }
    @{ version = 1; queued = $Token } | ConvertTo-Json -Compress
}

# Dot-sourcing only exposes functions to the isolated tests.
if ($MyInvocation.InvocationName -ne '.') { Invoke-Guard }
