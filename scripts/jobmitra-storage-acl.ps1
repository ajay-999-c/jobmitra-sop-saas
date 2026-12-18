#Requires -Version 5.1
<#
.SYNOPSIS
Audit Jobmitra's LocalSystem NTFS storage. Without switches this writes nothing.
.EXAMPLE
.\scripts\jobmitra-storage-acl.ps1
.EXAMPLE
.\scripts\jobmitra-storage-acl.ps1 -Repair
.EXAMPLE
.\scripts\jobmitra-storage-acl.ps1 -Rollback <SHA256 printed by Repair>
.NOTES
Keep both scripts together. Run from a trusted installation as an elevated
administrator or LocalSystem. Uses the NSSM service Python and its current
registry and ENV settings. No service restart, database access or OAuth calls.
Existing files keep their contents. Only checked objects under dedicated
resumes and proposals roots are eligible. Unexpected entries, explicit deny
rules, links or changed object identities block automatic repair. If interrupted,
retain every printed backup identifier and audit again before proceeding.
Repair only targets recognized V12 resume and proposal objects. OAuth, Inbox,
legacy roots and unrelated files are audit-only. Keep the protected backups in
Program Files\Jobmitra-Storage-ACL. Rollback restores original access (including
any formerly unsafe grants) only on the same, unchanged filesystem objects.
Exit 0 = V12 ready or rollback completed, 2 = V12 repair needed, 1 = blocked.
Review audit-only findings separately, even with exit 0.
#>
[CmdletBinding(DefaultParameterSetName='Audit')]
param(
    [ValidatePattern('^[\w .-]+$')][string]$Service = 'JobmitraV12Performance',
    [Parameter(Mandatory,ParameterSetName='Repair')][switch]$Repair,
    [Parameter(Mandatory,ParameterSetName='Rollback')]
    [ValidatePattern('^[0-9a-fA-F]{64}$')][string]$Rollback
)
$ErrorActionPreference = 'Stop'
try {
    $key = "HKLM:\SYSTEM\CurrentControlSet\Services\$Service"
    $params = Get-ItemProperty -LiteralPath "$key\Parameters"
    $python = $params.Application
    $repo = $params.AppDirectory
    if ((Get-ItemProperty -LiteralPath $key).ObjectName -ne 'LocalSystem' -or
        !(Test-Path -LiteralPath "$repo\src\jobmitra\modules\ats_v2\proposal_windows.py" -PathType Leaf) -or
        [IO.Path]::GetFileName($python) -ne 'python.exe') { throw 'service' }
    $mode = @()
    if ($Repair) { $mode = @('--repair') }
    if ($Rollback) { $mode = @('--rollback', $Rollback.ToLowerInvariant()) }
    & $python -I -B "$PSScriptRoot\jobmitra_storage_acl.py" $repo $Service @mode 2>$null
    exit $LASTEXITCODE
} catch {
    Write-Output 'BLOCKED: check the trusted NSSM installation, service account and Python environment.'
    exit 1
}
