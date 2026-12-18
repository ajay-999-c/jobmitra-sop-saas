#Requires -Version 5.1
#Requires -RunAsAdministrator
# Run Start in a dedicated Windows PowerShell console. Status/Stop use another console.
[CmdletBinding()]
param(
    [Parameter(Mandatory,Position=0)][ValidateSet('Start','Status','Stop')][string]$Action,
    [string]$Email = $env:JOBMITRA_QUICK_PILOT_EMAIL
)
$ErrorActionPreference = 'Stop'
$root = 'C:\Program Files\JobmitraQuickPilot'
$file = Join-Path $root 'active.json'
$folderAcl = [Security.AccessControl.DirectorySecurity]::new()
$folderAcl.SetSecurityDescriptorSddlForm('O:BAD:P(A;OICI;FA;;;SY)(A;OICI;FA;;;BA)')
$sections = [Security.AccessControl.AccessControlSections]'Owner,Access'
if (!(Test-Path -LiteralPath $root)) {
    if ($Action -ne 'Start') { Write-Output 'Pilot stopped.'; return }
    [IO.Directory]::CreateDirectory($root,$folderAcl) | Out-Null
}
if (((Get-Item -LiteralPath $root -Force).Attributes -band [IO.FileAttributes]::ReparsePoint) -or
    (Get-Acl -LiteralPath $root).GetSecurityDescriptorSddlForm($sections) -cne $folderAcl.GetSecurityDescriptorSddlForm($sections)) {
    throw 'Expected protected SYSTEM and Administrators pilot directory.'
}
function Test-PilotListener {
    $listeners = @(Get-NetTCPConnection -State Listen -LocalPort 8010 -ErrorAction SilentlyContinue)
    if ($listeners.Count -ne 1 -or $listeners[0].LocalAddress -ne '127.0.0.1') { return $false }
    $service = Get-CimInstance Win32_Service -Filter "Name='JobmitraV12Performance'"
    if ($service.State -ne 'Running' -or $service.StartName -notin @('LocalSystem','NT AUTHORITY\SYSTEM')) { return $false }
    $number = $listeners[0].OwningProcess
    for ($index=0; $index -lt 4 -and $number; $index++) {
        if ($number -eq $service.ProcessId) { return $true }
        $number = (Get-CimInstance Win32_Process -Filter "ProcessId=$number").ParentProcessId
    }
    return $false
}
function Test-PilotGate([string]$Url) {
    if ($Url -cnotmatch '^https://[a-z0-9-]+\.trycloudflare\.com$') { return $false }
    $request = [Net.HttpWebRequest]::Create('http://127.0.0.1:8010/_pilot/login')
    $request.Host = ([uri]$Url).Host
    $request.Proxy = $null
    $request.AllowAutoRedirect = $false
    $request.Timeout = 4000
    try {
        $response = $request.GetResponse()
        try { return [int]$response.StatusCode -eq 200 } finally { $response.Dispose() }
    } catch { return $false }
}
function Remove-PilotLease {
    for ($index=0; $index -lt 10; $index++) {
        try { [IO.File]::Delete($file); return } catch [IO.IOException] { Start-Sleep -Milliseconds 100 }
    }
    throw 'Could not revoke the pilot. Close the Start console immediately.'
}
if ($Action -eq 'Stop') {
    Remove-PilotLease
    Write-Output 'Pilot revoked. The Start console will close its connector.'
    return
}
if ($Action -eq 'Status') {
    Write-Output "NSSM loopback listener verified: $(Test-PilotListener)"
    if ((Test-Path -LiteralPath $file) -and ([datetime]::UtcNow-[IO.File]::GetLastWriteTimeUtc($file)).TotalSeconds -le 20) {
        $url = (Get-Content -LiteralPath $file -Raw | ConvertFrom-Json).origin
        if ((Test-PilotListener) -and (Test-PilotGate $url)) { Write-Output "Active pilot lease: $url"; return }
    }
    Write-Output 'No active pilot lease.'
    return
}
if (!(Test-PilotListener)) { throw 'Enable and verify the NSSM pilot on 127.0.0.1:8010 first.' }
if (Test-Path -LiteralPath $file) { throw 'Run Status and Stop before starting a new tunnel.' }
if ($Email -cnotmatch '^[a-z0-9][a-z0-9._+-]*@[a-z0-9.-]+\.[a-z]{2,}$' -or $Email.Length -gt 120) {
    throw 'Supply one exact approved lowercase employee email.'
}
$exe = (Get-Command cloudflared.exe -CommandType Application -ErrorAction Stop).Source
if ((Get-ChildItem Env: | Where-Object Name -Match '^(TUNNEL_|CLOUDFLARED_)') -or
    (Test-Path "$env:USERPROFILE\.cloudflared\config.y*ml")) {
    throw 'Use a clean Quick Tunnel environment without connector overrides.'
}
$secret = Read-Host 'New private Jobmitra passphrase from a password manager (24-128 characters)' -AsSecureString
if ($secret.Length -lt 24 -or $secret.Length -gt 128) { throw 'Use 24-128 characters.' }
$salt = [byte[]]::new(16)
$rng = [Security.Cryptography.RandomNumberGenerator]::Create()
$rng.GetBytes($salt)
$rng.Dispose()
$ptr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secret)
try {
    $kdf = [Security.Cryptography.Rfc2898DeriveBytes]::new(
        [Runtime.InteropServices.Marshal]::PtrToStringBSTR($ptr),$salt,600000,[Security.Cryptography.HashAlgorithmName]::SHA256)
    $hash = $kdf.GetBytes(32)
    $kdf.Dispose()
} finally {
    [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($ptr)
    $secret.Dispose()
}
$proc = [Diagnostics.Process]::new()
$proc.StartInfo.FileName = $exe
$proc.StartInfo.Arguments = "tunnel --url http://127.0.0.1:8010 --allowed-mail $Email"
$proc.StartInfo.UseShellExecute = $false
$proc.StartInfo.RedirectStandardError = $true
$proc.StartInfo.RedirectStandardOutput = $true
$owned = $false
$started = $false
try {
    $started = $proc.Start()
    $streams = @($proc.StandardError,$proc.StandardOutput)
    $reads = @($streams[0].ReadLineAsync(),$streams[1].ReadLineAsync())
    $deadline = [datetime]::UtcNow.AddSeconds(60)
    $protectedBanner = $false
    while (!$proc.HasExited) {
        for ($i=0; $i -lt 2; $i++) {
            if (!$reads[$i] -or !$reads[$i].IsCompleted) { continue }
            $line = $reads[$i].Result
            if ($null -eq $line) { $reads[$i]=$null; continue }
            $reads[$i] = $streams[$i].ReadLineAsync()
            if ($line -match 'Your protected quick Tunnel has been created!') { $protectedBanner=$true }
            if (!$owned -and $protectedBanner -and $line -cmatch '\|\s*(https://[a-z0-9-]+\.trycloudflare\.com)\s*\|') {
                $url = $Matches[1]
                $bytes = [Text.Encoding]::UTF8.GetBytes((@{
                    origin=$url; email=$Email; salt=[BitConverter]::ToString($salt).Replace('-','')
                    verifier=[BitConverter]::ToString($hash).Replace('-','')
                } | ConvertTo-Json -Compress))
                $acl = [Security.AccessControl.FileSecurity]::new()
                $acl.SetSecurityDescriptorSddlForm('O:BAD:P(A;;FA;;;SY)(A;;FA;;;BA)')
                $out = [IO.FileStream]::new($file,[IO.FileMode]::CreateNew,[Security.AccessControl.FileSystemRights]::Write,
                    [IO.FileShare]::None,4096,[IO.FileOptions]::WriteThrough,$acl)
                try { $owned=$true; $out.Write($bytes,0,$bytes.Length) } finally { $out.Dispose() }
                $created = [IO.File]::GetCreationTimeUtc($file)
                $next = [datetime]::UtcNow
                $deadline = $next.AddHours(8)
                if (!(Test-PilotGate $url)) { throw 'Host, employee or private pilot settings rejected.' }
                Write-Output "Protected URL: $url"
            }
        }
        if ([datetime]::UtcNow -gt $deadline) { throw 'Pilot timed out. A new protected tunnel is required.' }
        if ($owned) {
            if (!(Test-Path -LiteralPath $file) -or [IO.File]::GetCreationTimeUtc($file) -ne $created) { break }
            if ([datetime]::UtcNow -ge $next) {
                if (!(Test-PilotListener)) { throw 'Lost the NSSM loopback listener.' }
                try { [IO.File]::SetLastWriteTimeUtc($file,[datetime]::UtcNow) }
                catch [IO.IOException] { Start-Sleep -Milliseconds 200; continue }
                $next = [datetime]::UtcNow.AddSeconds(5)
            }
        }
        Start-Sleep -Milliseconds 100
    }
    if (!$owned) { throw 'Protected Quick Tunnel was not confirmed.' }
} finally {
    if ($started -and !$proc.HasExited) { $proc.Kill(); $proc.WaitForExit() }
    if ($owned -and [IO.File]::GetCreationTimeUtc($file) -eq $created) { Remove-PilotLease }
    $proc.Dispose()
}
