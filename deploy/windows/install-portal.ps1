[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$PortalHost,
    [ValidateRange(1, 65535)][int]$Port = 8445
)
$ErrorActionPreference = 'Stop'

# Pin a stable node ID. Never let the browser or an HTTP proxy resolve the name.
$cli = Join-Path $env:ProgramFiles 'Tailscale\tailscale.exe'
$state = & $cli status --json | ConvertFrom-Json
if ($LASTEXITCODE -ne 0 -or $state.BackendState -ne 'Running') { throw '请先连接 Tailscale。' }
$peers = @($state.Peer.PSObject.Properties.Value | Where-Object {
    $_.DNSName -and $_.DNSName.TrimEnd('.') -eq $PortalHost.TrimEnd('.')
})
if ($peers.Count -ne 1 -or $peers[0].ID -cnotmatch '^[A-Za-z0-9_-]+$') {
    throw '请使用目标门户在当前 Tailscale 网络中的完整设备域名。'
}
$peerId = $peers[0].ID
$source = Join-Path $PSScriptRoot 'open_portal.py'
$python = & py.exe -3.12 -I -c 'import sys; print(sys.executable)'
if ($LASTEXITCODE -ne 0) { throw '需要 Python 3.12。' }
$pythonw = Join-Path (Split-Path -Parent $python) 'pythonw.exe'
if (-not (Test-Path -LiteralPath $pythonw -PathType Leaf)) { throw '找不到 pythonw.exe。' }
& $python -I -B $source $peerId $Port --check
if ($LASTEXITCODE -ne 0) { throw '门户直连检查失败，未安装快捷方式。' }

$root = Join-Path $env:LOCALAPPDATA 'ScreenControlNextPortal'
$installed = Join-Path $root 'open_portal.py'
$label = '设备工作台（Tailscale 直连）'
$shell = New-Object -ComObject WScript.Shell
$links = foreach ($location in 'DesktopDirectory', 'Programs') {
    $file = Join-Path ([Environment]::GetFolderPath($location)) "$label.lnk"
    $link = $shell.CreateShortcut($file)
    if ((Test-Path -LiteralPath $file) -and -not $link.Arguments.Contains('"' + $installed + '"')) {
        throw "同名快捷方式已存在，未覆盖 $file"
    }
    $link
}
New-Item -ItemType Directory -Path $root -Force | Out-Null
Copy-Item -LiteralPath $source -Destination $installed -Force
foreach ($link in $links) {
    $link.TargetPath = $pythonw
    $link.Arguments = '-I -B "{0}" {1} {2}' -f $installed, $peerId, $Port
    $link.WorkingDirectory = $root
    $link.IconLocation = "$env:SystemRoot\System32\mstsc.exe,0"
    $link.Description = '使用独立 Chrome 窗口，通过 Tailscale 直接访问设备工作台'
    $link.Save()
    Write-Output $link.FullName
}
