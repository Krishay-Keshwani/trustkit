<#
.SYNOPSIS
  trust-endpoint: READ-ONLY endpoint posture collector for Windows (PowerShell 5.1+).

.DESCRIPTION
  Collects one JSON object matching the trustkit "devices" dataset contract:
    device_id, email, os, os_version, encrypted, screen_lock, antimalware,
    firewall, auto_update, last_seen
  Every posture value is $true, $false or $null. $null means "could not be determined"
  (missing cmdlet, no permission, not configured). A value is never guessed to be true.

  This script only READS. It never changes OS settings, services, registry values or files.
  No administrator rights are required; some probes are more precise when elevated and
  degrade to $null otherwise.

  Output goes to stdout. With -PostUrl the record is also sent to the portal as a JSON list
  signed with HMAC-SHA256 (header X-Trust-Signature: sha256=<hex>). The secret is read from the
  environment variable TRUST_INGEST_SECRET and is never printed, logged or put in a URL.

.PARAMETER Email
  Owner of the device. Falls back to env TRUST_ENDPOINT_EMAIL. Optional.

.PARAMETER PostUrl
  Portal base URL or full ingest URL. If it has no /api/ingest/ path,
  /api/ingest/endpoint-agent/devices is appended. Must be https (http only for localhost).

.PARAMETER Pretty
  Pretty-print the JSON instead of a single compact line.

.EXAMPLE
  powershell -NoProfile -ExecutionPolicy Bypass -File trust-endpoint.ps1 -Email alice@example.com
#>
[CmdletBinding()]
param(
    [string]$Email,
    [string]$PostUrl,
    [switch]$Pretty
)

$ErrorActionPreference = 'SilentlyContinue'
$script:Debug = [bool]$env:TRUST_ENDPOINT_DEBUG      # set to any value to print probe diagnostics to stderr

function Write-Diag([string]$Message) {
    if ($script:Debug) { [Console]::Error.WriteLine("trust-endpoint: $Message") }
}

function Get-RegValue([string]$Path, [string]$Name) {
    try {
        $item = Get-ItemProperty -LiteralPath $Path -Name $Name -ErrorAction Stop
        return $item.$Name
    } catch { return $null }
}

# ----------------------------------------------------------------------------- identity
function Get-DeviceId {
    # Stable per machine, derived from the machine GUID; the raw GUID/serial is never emitted.
    $guid = Get-RegValue 'HKLM:\SOFTWARE\Microsoft\Cryptography' 'MachineGuid'
    if (-not $guid) { return $null }
    $bytes = [Text.Encoding]::UTF8.GetBytes('trust-endpoint/v1:' + ([string]$guid).ToLowerInvariant())
    $sha = [Security.Cryptography.SHA256]::Create()
    try { return ([BitConverter]::ToString($sha.ComputeHash($bytes)) -replace '-', '').ToLowerInvariant() }
    finally { $sha.Dispose() }
}

function Get-OsVersion {
    try {
        $os = Get-CimInstance -ClassName Win32_OperatingSystem -ErrorAction Stop
        if ($os.Version) { return [string]$os.Version }
    } catch { Write-Diag 'Win32_OperatingSystem unavailable' }
    try { return [Environment]::OSVersion.Version.ToString() } catch { return $null }
}

# ----------------------------------------------------------------------------- posture probes
function Get-Encrypted {
    $drive = $env:SystemDrive; if (-not $drive) { $drive = 'C:' }
    # 1) BitLocker cmdlet (needs elevation on most builds)
    if (Get-Command Get-BitLockerVolume -ErrorAction SilentlyContinue) {
        try {
            $v = Get-BitLockerVolume -MountPoint $drive -ErrorAction Stop
            if ($v -and $null -ne $v.ProtectionStatus) { return ([string]$v.ProtectionStatus -match '^(On|1)$') }
        } catch { Write-Diag 'Get-BitLockerVolume failed' }
    }
    # 2) CIM provider (needs elevation)
    try {
        $vol = Get-CimInstance -Namespace 'root/cimv2/security/microsoftvolumeencryption' `
            -ClassName Win32_EncryptableVolume -Filter "DriveLetter='$drive'" -ErrorAction Stop
        if ($vol -and $null -ne $vol.ProtectionStatus) {
            if ([int]$vol.ProtectionStatus -eq 1) { return $true }
            if ([int]$vol.ProtectionStatus -eq 0) { return $false }
        }
    } catch { Write-Diag 'Win32_EncryptableVolume unavailable' }
    # 3) Shell property (works without elevation): 1 = BitLocker protection on, 0 = off
    try {
        $shell = New-Object -ComObject Shell.Application
        $p = $shell.NameSpace($drive + '\').Self.ExtendedProperty('System.Volume.BitLockerProtection')
        if ($null -ne $p) {
            if ([int]$p -eq 1) { return $true }
            if ([int]$p -eq 0) { return $false }
        }
    } catch { Write-Diag 'Shell BitLocker property unavailable' }
    return $null
}

function Get-Antimalware {
    $defender = $null
    if (Get-Command Get-MpComputerStatus -ErrorAction SilentlyContinue) {
        try {
            $mp = Get-MpComputerStatus -ErrorAction Stop
            if ($null -ne $mp.AntivirusEnabled -and $null -ne $mp.RealTimeProtectionEnabled) {
                $defender = ([bool]$mp.AntivirusEnabled -and [bool]$mp.RealTimeProtectionEnabled)
            }
        } catch { Write-Diag 'Get-MpComputerStatus failed' }
    }
    if ($defender -eq $true) { return $true }
    # Security Center (workstation SKUs): productState bit 0x1000 = product enabled
    try {
        $products = @(Get-CimInstance -Namespace 'root/SecurityCenter2' -ClassName AntiVirusProduct -ErrorAction Stop)
        if ($products.Count -gt 0) {
            foreach ($p in $products) {
                if (([int]$p.productState -band 0x1000) -ne 0) { return $true }
            }
            return $false
        }
    } catch { Write-Diag 'SecurityCenter2 unavailable' }
    return $defender    # $false when Defender reported disabled and nothing else is known, else $null
}

function Get-Firewall {
    if (Get-Command Get-NetFirewallProfile -ErrorAction SilentlyContinue) {
        try {
            $profiles = @(Get-NetFirewallProfile -ErrorAction Stop)
            if ($profiles.Count -gt 0) {
                $states = @($profiles | ForEach-Object { [string]$_.Enabled })
                if ($states -contains 'False') { return $false }
                if (@($states | Where-Object { $_ -ne 'True' }).Count -eq 0) { return $true }
                return $null          # NotConfigured / unknown
            }
        } catch { Write-Diag 'Get-NetFirewallProfile failed' }
    }
    # Registry fallback (readable without elevation)
    $base = 'HKLM:\SYSTEM\CurrentControlSet\Services\SharedAccess\Parameters\FirewallPolicy'
    $vals = @()
    foreach ($p in 'DomainProfile', 'StandardProfile', 'PublicProfile') {
        $vals += , (Get-RegValue "$base\$p" 'EnableFirewall')
    }
    if ($vals -contains 0) { return $false }
    if (@($vals | Where-Object { $_ -ne 1 }).Count -eq 0) { return $true }
    return $null
}

function Get-ScreenLock {
    $limit = 900
    # Machine inactivity limit policy (seconds)
    $inact = Get-RegValue 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Policies\System' 'InactivityTimeoutSecs'
    if ($null -ne $inact -and [int]$inact -gt 0) {
        if ([int]$inact -le $limit) { return $true }
        $inactTooLong = $true
    }
    # Screen saver: policy key overrides the user setting
    $pol = 'HKCU:\Software\Policies\Microsoft\Windows\Control Panel\Desktop'
    $usr = 'HKCU:\Control Panel\Desktop'
    $active = Get-RegValue $pol 'ScreenSaveActive';    if ($null -eq $active)  { $active  = Get-RegValue $usr 'ScreenSaveActive' }
    $secure = Get-RegValue $pol 'ScreenSaverIsSecure'; if ($null -eq $secure)  { $secure  = Get-RegValue $usr 'ScreenSaverIsSecure' }
    $timeout = Get-RegValue $pol 'ScreenSaveTimeOut';  if ($null -eq $timeout) { $timeout = Get-RegValue $usr 'ScreenSaveTimeOut' }
    $configured = ($null -ne $active) -or ($null -ne $secure) -or ($null -ne $timeout)
    if ($configured) {
        $t = 0; [void][int]::TryParse([string]$timeout, [ref]$t)
        if ([string]$active -eq '1' -and [string]$secure -eq '1' -and $t -gt 0 -and $t -le $limit) { return $true }
        return $false
    }
    if ($inactTooLong) { return $false }
    return $null    # nothing configured; lock via other mechanisms (e.g. MDM, sleep) is not assessed
}

function Get-AutoUpdate {
    $policy = 'HKLM:\SOFTWARE\Policies\Microsoft\Windows\WindowsUpdate\AU'
    if ((Get-RegValue $policy 'NoAutoUpdate') -eq 1) { return $false }
    if ((Get-RegValue $policy 'AUOptions') -eq 1) { return $false }          # 1 = never check
    $start = Get-RegValue 'HKLM:\SYSTEM\CurrentControlSet\Services\wuauserv' 'Start'
    if ($null -eq $start) { return $null }
    return ([int]$start -ne 4)                                                 # 4 = disabled
}

# ----------------------------------------------------------------------------- output / post
function Get-HmacHex([string]$Secret, [byte[]]$Body) {
    $h = New-Object Security.Cryptography.HMACSHA256 (, [Text.Encoding]::UTF8.GetBytes($Secret))
    try { return ([BitConverter]::ToString($h.ComputeHash($Body)) -replace '-', '').ToLowerInvariant() }
    finally { $h.Dispose() }
}

function Resolve-IngestUrl([string]$Url) {
    $uri = $null
    if (-not [Uri]::TryCreate($Url, [UriKind]::Absolute, [ref]$uri)) { throw 'PostUrl is not a valid absolute URL' }
    $isLocal = $uri.Host -in 'localhost', '127.0.0.1', '::1', '[::1]'
    if ($uri.Scheme -ne 'https' -and -not ($uri.Scheme -eq 'http' -and $isLocal)) { throw 'PostUrl must be https' }
    if ($uri.Query) { throw 'PostUrl must not carry a query string (no tokens in URLs)' }
    if ($uri.AbsolutePath -notmatch '/api/ingest/') { return $Url.TrimEnd('/') + '/api/ingest/endpoint-agent/devices' }
    return $Url
}

if (-not $Email) { $Email = $env:TRUST_ENDPOINT_EMAIL }
if ($Email) { $Email = $Email.Trim().ToLowerInvariant() } else { $Email = $null }

$record = [ordered]@{
    device_id   = Get-DeviceId
    email       = $Email
    os          = 'windows'
    os_version  = Get-OsVersion
    encrypted   = Get-Encrypted
    screen_lock = Get-ScreenLock
    antimalware = Get-Antimalware
    firewall    = Get-Firewall
    auto_update = Get-AutoUpdate
    last_seen   = (Get-Date).ToUniversalTime().ToString("yyyy-MM-dd'T'HH:mm:ss'Z'")
}

if ($Pretty) { $json = $record | ConvertTo-Json } else { $json = $record | ConvertTo-Json -Compress }
Write-Output $json

if ($PostUrl) {
    $secret = $env:TRUST_INGEST_SECRET
    if (-not $secret) {
        [Console]::Error.WriteLine('trust-endpoint: TRUST_INGEST_SECRET is not set; refusing to send an unsigned record')
        exit 3
    }
    try {
        $url = Resolve-IngestUrl $PostUrl
        $body = '[' + ($record | ConvertTo-Json -Compress) + ']'    # the portal expects a JSON list
        $bytes = [Text.Encoding]::UTF8.GetBytes($body)
        $sig = Get-HmacHex $secret $bytes
        try { [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12 } catch { }
        $resp = Invoke-WebRequest -Uri $url -Method Post -Body $bytes -ContentType 'application/json' `
            -Headers @{ 'X-Trust-Signature' = "sha256=$sig" } -UseBasicParsing -ErrorAction Stop
        [Console]::Error.WriteLine("trust-endpoint: POST status=$([int]$resp.StatusCode) bytes=$($bytes.Length)")
    } catch {
        $code = $null
        if ($_.Exception.Response) { $code = [int]$_.Exception.Response.StatusCode }
        [Console]::Error.WriteLine("trust-endpoint: POST failed status=$code")    # never echo body/headers
        exit 4
    }
}
