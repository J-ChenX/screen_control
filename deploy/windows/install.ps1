[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$Binary,
    [Parameter(Mandatory)][ipaddress]$TailnetIP,
    [Parameter(Mandatory)][string]$Fleet,
    [int]$Port = 18445
)
$ErrorActionPreference = 'Stop'
$ipBytes = $TailnetIP.GetAddressBytes()
if ($ipBytes.Length -ne 4 -or $ipBytes[0] -ne 100 -or $ipBytes[1] -lt 64 -or $ipBytes[1] -gt 127) {
    throw 'Supply this computer''s Tailscale IPv4 address.'
}
if ($Port -lt 1 -or $Port -gt 65535 -or $Fleet -notmatch '^[\d.]+:\d+$') {
    throw 'Supply a TCP port and a fleet IPv4:port.'
}
$binarySource = (Resolve-Path -LiteralPath $Binary).Path
$root = Join-Path $env:LOCALAPPDATA ScreenControlNext
$private = Join-Path $root private
$identity = [System.Security.Principal.WindowsIdentity]::GetCurrent()
$taskName = 'ScreenControlNext-Desktop'
New-Item $private -ItemType Directory -Force | Out-Null
$acl = Get-Acl -LiteralPath $private
$acl.SetAccessRuleProtection($true,$false)
foreach ($rule in @($acl.Access)) { $acl.RemoveAccessRuleSpecific($rule) }
foreach ($sid in @($identity.User, [System.Security.Principal.SecurityIdentifier]'S-1-5-18')) {
    $ace = [System.Security.AccessControl.FileSystemAccessRule]::new($sid, 'FullControl', 'ContainerInherit, ObjectInherit', 'None', 'Allow')
    $acl.AddAccessRule($ace)
}
Set-Acl $private $acl
$operator = Join-Path $private operator
if (-not (Test-Path $operator)) {
    $bytes = New-Object byte[] 32
    $rng = [Security.Cryptography.RandomNumberGenerator]::Create()
    try { $rng.GetBytes($bytes) } finally { $rng.Dispose() }
    [IO.File]::WriteAllText($operator, [Convert]::ToBase64String($bytes))
}
$runtime = Join-Path $root runtime
$python = Join-Path $runtime Scripts\python.exe
if (-not (Test-Path $python)) {
    & py -3.12 -m venv $runtime
    if ($LASTEXITCODE) { throw 'Python 3.12 venv creation failed.' }
}
& $python -m pip install --disable-pip-version-check --only-binary=:all: 'aiortc==1.17.0' 'aioice==0.15.1' 'dxcam==0.3.0' 'av==19.0.2' 'numpy==2.5.5'
if ($LASTEXITCODE) {throw 'Media package installation failed.'}
$listen = '{0}:{1}' -f $TailnetIP,$Port
$installed = Join-Path $root screen-control-next.exe
$existing = Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue
$agents = @(Get-Process -Name 'screen-control-next' -ErrorAction SilentlyContinue | Where-Object Path -eq $installed)
if ($agents.Count) {
    $status = Invoke-RestMethod -Uri "http://$listen/status" -TimeoutSec 5
    if ($status.occupied) { throw 'The existing agent has an active lease. Retry after release.' }
}
if ($existing -and $existing.State -eq 'Running') {
    Stop-ScheduledTask -TaskName $taskName
    for ($i=0;$i -lt 30 -and (Get-ScheduledTask $taskName).State -eq 'Running';$i++) {
        Start-Sleep -Milliseconds 150
    }
}
foreach ($agent in $agents) {
    if (-not $agent.HasExited) { $agent.Kill(); $agent.WaitForExit() }
}
if ($binarySource -ne $installed) {Copy-Item -LiteralPath $binarySource -Destination $installed -Force}
$launcher = Join-Path $root launch.py
$source = Join-Path $PSScriptRoot launch.py
if ($launcher -ne $source) {Copy-Item $source $launcher -Force}
@{listen=$listen;fleet=$Fleet} | ConvertTo-Json | Set-Content (Join-Path $root listen.json) -Encoding UTF8
$action = New-ScheduledTaskAction -WorkingDirectory $root -Execute (Join-Path $runtime Scripts\pythonw.exe) -Argument ('"{0}"' -f $launcher)
$principal = New-ScheduledTaskPrincipal -UserId $identity.Name -LogonType Interactive -RunLevel Limited
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $identity.Name
$settings = New-ScheduledTaskSettingsSet -ExecutionTimeLimit ([TimeSpan]::Zero) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
Register-ScheduledTask -TaskName $taskName -Action $action -Principal $principal -Trigger $trigger -Settings $settings -Force | Out-Null
Start-ScheduledTask -TaskName $taskName
"Started interactive task $taskName for $listen. Credentials are in $operator."
