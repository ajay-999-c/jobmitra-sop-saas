#Requires -Version 5.1
#Requires -RunAsAdministrator
# Run with Windows PowerShell 5.1 under an elevated administrator account.
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$Mapping,
    [switch]$Revoke
)
$ErrorActionPreference = 'Stop'
if ($Mapping -cnotmatch '^[a-z0-9][a-z0-9._+-]*@[a-z0-9.-]+\.[a-z]{2,}\|[a-z0-9][a-z0-9._+-]*@[a-z0-9.-]+\.[a-z]{2,}\|[0-9a-f-]{36}\z') {
    throw 'Use one lowercase Tailscale login|employee email|staff UUID mapping.'
}
$id = [guid]::ParseExact($Mapping.Split('|')[2], 'D')
$root = 'C:\Program Files\JobmitraTailscale'
$file = Join-Path $root "$id.json"
$folderAcl = [Security.AccessControl.DirectorySecurity]::new()
$folderAcl.SetSecurityDescriptorSddlForm('O:BAD:P(A;OICI;FA;;;SY)(A;OICI;FA;;;BA)')
$sections = [Security.AccessControl.AccessControlSections]'Owner,Access'
if (!(Test-Path -LiteralPath $root)) {
    if ($Revoke) { return }
    [IO.Directory]::CreateDirectory($root,$folderAcl) | Out-Null
}
if (((Get-Item -LiteralPath $root -Force).Attributes -band [IO.FileAttributes]::ReparsePoint) -or
    (Get-Acl -LiteralPath $root).GetSecurityDescriptorSddlForm($sections) -cne $folderAcl.GetSecurityDescriptorSddlForm($sections)) {
    throw 'Expected protected SYSTEM and Administrators directory.'
}
if ($Revoke) {
    if (Test-Path -LiteralPath $file) {
        if ((Get-Item -LiteralPath $file -Force).Attributes -band [IO.FileAttributes]::ReparsePoint) {
            throw 'Unsafe verifier path.'
        }
        [IO.File]::Delete($file)
    }
    return
}
if (Test-Path -LiteralPath $file) { throw 'Revoke the previous credential before replacing it.' }
$secret = Read-Host 'New private Jobmitra passphrase from a password manager (8-128 characters)' -AsSecureString
if ($secret.Length -lt 8 -or $secret.Length -gt 128) { throw 'Use 8-128 characters.' }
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
$bytes = [Text.Encoding]::UTF8.GetBytes((@{
    mapping=$Mapping
    salt=[BitConverter]::ToString($salt).Replace('-','')
    verifier=[BitConverter]::ToString($hash).Replace('-','')
} | ConvertTo-Json -Compress))
$acl = [Security.AccessControl.FileSecurity]::new()
$acl.SetSecurityDescriptorSddlForm('O:BAD:P(A;;FA;;;SY)(A;;FA;;;BA)')
$out = [IO.FileStream]::new($file,[IO.FileMode]::CreateNew,[Security.AccessControl.FileSystemRights]::Write,
    [IO.FileShare]::None,4096,[IO.FileOptions]::WriteThrough,$acl)
try { $out.Write($bytes,0,$bytes.Length) } finally { $out.Dispose() }
