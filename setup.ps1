<#
.SYNOPSIS
    Windows side of the goad install. goad.sh --setup copies this file to C:\goad\setup\ and runs it
    elevated; run it by hand only to look (-Check).

.DESCRIPTION
    Each step checks first and acts only when needed, and prints "<step>: ok", "<step>: changed" or
    "<step>: failed: <reason>" (with -Check: "<step>: would change: <what>").

      packer       winget install Hashicorp.Packer when packer.exe is not found
      7zip         winget install 7zip.7zip when 7z.exe is not found
      vmnet        create the host-only network (never modifies one that exists on another subnet)
      wsl network  networkingMode=mirrored -> nat in %USERPROFILE%\.wslconfig (backup: .wslconfig.bak)
      ca           for each intercepted host in -Hosts (comma-separated, found by goad/host/tls.py in WSL),
                   handshake from Windows, take the root of the chain Windows builds, export it to -CaDir

    Exit codes: 0 everything ok or changed, 1 a step failed, 10 (-Check only) some step would act.
#>
param(
    [switch]$Check,
    [string]$Hosts = '',
    [string]$CaDir = 'C:\goad\certs',
    [string]$VmNet = 'VMnet2',
    [string]$IpRange = '192.168.56',
    [string]$VmwareDir = 'C:\Program Files (x86)\VMware\VMware Workstation',
    [string]$Log = 'C:\goad\setup\setup.log'
)
$ErrorActionPreference = 'Stop'
$script:failed = $false
$script:wouldAct = $false

New-Item -ItemType Directory -Force -Path (Split-Path $Log) | Out-Null
Set-Content -Path $Log -Value '' -Encoding UTF8

function Say([string]$line) {
    Write-Host $line
    Add-Content -Path $Log -Value $line -Encoding UTF8
}

function Report([string]$step, [string]$status, [string]$detail = '') {
    if ($status -eq 'failed') { $script:failed = $true }
    if ($status -eq 'would change') { $script:wouldAct = $true }
    if ($detail) { Say "${step}: ${status}: $detail" } else { Say "${step}: $status" }
}

function Test-Admin {
    $principal = New-Object Security.Principal.WindowsPrincipal([Security.Principal.WindowsIdentity]::GetCurrent())
    return $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
}

# Run a native program, appending its output to the log. Under $ErrorActionPreference = 'Stop', PowerShell 5.1
# turns the first stderr line of a native program into a terminating error; Continue keeps the run going.
function Invoke-Native([string]$exe, [string[]]$argv) {
    $ErrorActionPreference = 'Continue'
    & $exe @argv 2>&1 | ForEach-Object { Add-Content -Path $Log -Value "  $_" -Encoding UTF8 }
    $code = $LASTEXITCODE
    Add-Content -Path $Log -Value "  $exe $($argv -join ' ') -> $code" -Encoding UTF8
    return $code
}

function Invoke-Winget([string]$step, [string]$id) {
    $code = Invoke-Native 'winget' @('install', '--id', $id, '-e', '--silent', '--accept-source-agreements',
        '--accept-package-agreements')
    if ($code -ne 0) { Report $step 'failed' "winget install $id exited $code" }
    else { Report $step 'changed' "installed $id" }
}

function Find-Packer {
    $cmd = Get-Command packer.exe -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }
    $found = Get-ChildItem -Path "$env:LOCALAPPDATA\Microsoft\WinGet\Packages\Hashicorp.Packer_*\packer.exe" `
        -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($found) { return $found.FullName }
    return $null
}

function Find-7Zip {
    $cmd = Get-Command 7z.exe -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }
    if (Test-Path 'C:\Program Files\7-Zip\7z.exe') { return 'C:\Program Files\7-Zip\7z.exe' }
    return $null
}

function Step-Tool([string]$step, [string]$id, [scriptblock]$find) {
    $path = & $find
    if ($path) { Report $step 'ok' $path; return }
    if ($Check) { Report $step 'would change' "winget install $id"; return }
    Invoke-Winget $step $id
}

function Get-VmnetAddress {
    $ip = Get-NetIPAddress -AddressFamily IPv4 -InterfaceAlias "VMware Network Adapter $VmNet" -ErrorAction SilentlyContinue |
        Select-Object -First 1
    if ($ip) { return $ip.IPAddress }
    return $null
}

# True when the host adapter exists without an IPv4 address (disabled, or no address). VMware's registry
# keeps a key for every vmnet slot, used or not, so it cannot tell whether a network exists.
function Test-VmnetConfigured {
    return [bool](Get-NetAdapter -IncludeHidden -Name "VMware Network Adapter $VmNet" -ErrorAction SilentlyContinue)
}

function Step-Vmnet {
    $want = "$IpRange.1"
    $found = Get-VmnetAddress
    if ($found -eq $want) { Report 'vmnet' 'ok' "$VmNet $want"; return }
    if ($found) {
        Report 'vmnet' 'failed' "$VmNet exists with $found, expected $want; goad will not change it (fix it in Virtual Network Editor)"
        return
    }
    if (Test-VmnetConfigured) {
        Report 'vmnet' 'failed' "$VmNet's host adapter exists without an IPv4 address (disabled?); goad will not change it (in Virtual Network Editor: host-only, $IpRange.0/24, connect a host virtual adapter)"
        return
    }
    if ($Check) { Report 'vmnet' 'would change' "create $VmNet host-only $IpRange.0/24"; return }
    $vnetlib = Join-Path $VmwareDir 'vnetlib.exe'
    if (-not (Test-Path $vnetlib)) { Report 'vmnet' 'failed' "vnetlib.exe not found in $VmwareDir"; return }
    $name = $VmNet.ToLower()
    # vnetlib.exe command line, as used by Virtual Network Editor
    $commands = @(
        @('add', 'adapter', $name),
        @('set', 'vnet', $name, 'mask', '255.255.255.0'),
        @('set', 'vnet', $name, 'addr', "$IpRange.0"),
        @('set', 'adapter', $name, 'addr', $want),
        @('remove', 'dhcp', $name),
        @('update', 'adapter', $name)
    )
    foreach ($argv in $commands) {
        [void](Invoke-Native $vnetlib (@('--') + $argv))
    }
    $found = $null
    foreach ($i in 1..15) {
        $found = Get-VmnetAddress
        if ($found -eq $want) { break }
        Start-Sleep -Seconds 2
    }
    if ($found -eq $want) { Report 'vmnet' 'changed' "created $VmNet $want" }
    else { Report 'vmnet' 'failed' "created $VmNet but its adapter has '$found', expected $want (see $Log)" }
}

function Step-WslNetwork {
    $path = Join-Path $env:USERPROFILE '.wslconfig'
    if (-not (Test-Path $path)) { Report 'wsl network' 'ok' 'nat (no .wslconfig)'; return }
    $lines = @(Get-Content -Path $path)
    $section = ''
    $hit = -1
    for ($i = 0; $i -lt $lines.Count; $i++) {
        $line = $lines[$i].Trim()
        if ($line -match '^\[(.+)\]$') { $section = $Matches[1].Trim().ToLower(); continue }
        if ($section -eq 'wsl2' -and $line -match '^networkingMode\s*=\s*mirrored\s*$') { $hit = $i }
    }
    if ($hit -lt 0) { Report 'wsl network' 'ok' 'not mirrored'; return }
    if ($Check) { Report 'wsl network' 'would change' "networkingMode=mirrored -> nat in $path"; return }
    Copy-Item -Path $path -Destination "$path.bak" -Force
    $lines[$hit] = 'networkingMode=nat'
    [IO.File]::WriteAllLines($path, [string[]]$lines)   # UTF-8 without BOM, CRLF
    Report 'wsl network' 'changed' "networkingMode=nat in $path (backup $path.bak); run wsl --shutdown"
}

function Test-InRootStore([string]$thumbprint) {
    return (Test-Path "Cert:\LocalMachine\Root\$thumbprint") -or (Test-Path "Cert:\CurrentUser\Root\$thumbprint")
}

function Get-Slug([System.Security.Cryptography.X509Certificates.X509Certificate2]$cert) {
    $name = $cert.GetNameInfo([System.Security.Cryptography.X509Certificates.X509NameType]::SimpleName, $false)
    $slug = ($name.ToLower() -replace '[^a-z0-9]+', '-').Trim('-')
    if (-not $slug) { $slug = $cert.Thumbprint.ToLower() }
    return $slug
}

function Get-ChainRoot([string]$hostName) {
    # Windows builds the chain with the intermediates the server sends; the proxy's intermediate is
    # in no store, so a chain built from the leaf alone would stop short of the root.
    $script:chainRoot = $null
    $callback = [Net.Security.RemoteCertificateValidationCallback] {
        param($sender, $cert, $chain, $errors)
        $elements = $chain.ChainElements
        $script:chainRoot = New-Object System.Security.Cryptography.X509Certificates.X509Certificate2($elements[$elements.Count - 1].Certificate)
        return $true
    }
    $tcp = New-Object Net.Sockets.TcpClient($hostName, 443)
    try {
        $stream = New-Object Net.Security.SslStream($tcp.GetStream(), $false, $callback)
        $stream.AuthenticateAsClient($hostName)
        $stream.Dispose()
    } finally { $tcp.Close() }
    return $script:chainRoot
}

function Step-Ca {
    $names = @($Hosts -split ',' | ForEach-Object { $_.Trim() } | Where-Object { $_ })
    if ($names.Count -eq 0) { Report 'ca' 'ok' 'no interception'; return }

    $roots = @{}
    foreach ($name in $names) {
        try { $root = Get-ChainRoot $name }
        catch { Report 'ca' 'failed' "${name}: $($_.Exception.Message)"; continue }
        if (-not $root -or $root.Subject -ne $root.Issuer -or -not (Test-InRootStore $root.Thumbprint)) {
            $subject = if ($root) { $root.Subject } else { 'nothing' }
            Report 'ca' 'failed' "${name}: chain ends at '$subject', not a root trusted in the Windows store"
            continue
        }
        $roots[$root.Thumbprint] = $root
    }

    $have = @{}
    if (Test-Path $CaDir) {
        foreach ($file in Get-ChildItem -Path $CaDir -File | Where-Object { $_.Extension -in '.cer', '.crt' }) {
            try {
                $existing = New-Object System.Security.Cryptography.X509Certificates.X509Certificate2($file.FullName)
                $have[$existing.Thumbprint] = $file.FullName
            } catch { }
        }
    }
    foreach ($root in $roots.Values) {
        if ($have.ContainsKey($root.Thumbprint)) { Report 'ca' 'ok' "$($root.Subject) in $($have[$root.Thumbprint])"; continue }
        $target = Join-Path $CaDir "$(Get-Slug $root).cer"
        if ($Check) { Report 'ca' 'would change' "export $($root.Subject) to $target"; continue }
        New-Item -ItemType Directory -Force -Path $CaDir | Out-Null
        [IO.File]::WriteAllBytes($target, $root.Export([System.Security.Cryptography.X509Certificates.X509ContentType]::Cert))
        Report 'ca' 'changed' "exported $($root.Subject) to $target"
    }
}

if (-not $Check -and -not (Test-Admin)) {
    Say 'setup.ps1: run elevated (goad.sh --setup does this), or pass -Check to only look'
    exit 1
}

foreach ($step in @(
        { Step-Tool 'packer' 'Hashicorp.Packer' { Find-Packer } },
        { Step-Tool '7zip' '7zip.7zip' { Find-7Zip } },
        { Step-Vmnet },
        { Step-WslNetwork },
        { Step-Ca })) {
    try { & $step } catch { Report 'error' 'failed' $_.Exception.Message }
}

if ($script:failed) { exit 1 }
if ($Check -and $script:wouldAct) { exit 10 }
exit 0
