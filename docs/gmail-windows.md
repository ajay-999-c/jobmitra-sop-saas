# Gmail sending under Windows NSSM LocalSystem

Gmail stays disabled by default. `mac_loopback` preserves the existing Mac
development boundary. `windows_office` is a separate explicit deployment requiring
Windows, V12, an approved Office LAN allowlist and LocalSystem. Forwarded client
headers and clients/Hosts outside the allowlist remain rejected. Recruiter UUIDs
and declared names are not authenticated employee identities: send history records
shared Office LAN authorization and leaves `sent_by` unset.

Gmail configuration, missing/unsafe files and revoked authorization disable only
Gmail, with sanitized status/errors. Recruitment can still start. The global Office
LAN and database startup checks remain strict; they are not bypassed for Gmail.

The candidate's current canonical registered address and recipient snapshot still
determine the MIME recipient. Existing review/Send Email confirmation, send-only
scope, immutable history, request claims, ambiguous-outcome handling, resend
confirmation and duplicate prevention are unchanged. No attachments or new email
templates are introduced. A Gmail acceptance ID is not proof of delivery.

## Storage and authorization prerequisites

- Verify NSSM `JobmitraV12` still runs as LocalSystem. Other identities and
  impersonating threads are refused by the vault.
- Keep the credential/token paths outside the checkout and all public/document
  directories. They must share a private directory on a local NTFS volume.
- The vault reuses the existing pinned-handle Windows storage checks for NTFS,
  protected DACLs, trusted SYSTEM/Administrators ownership, private allow entries,
  regular single-linked files and absence of reparse points/junctions. It does not
  repair ACLs. No Everyone grant or permissive fallback exists.
- Both `.json` files contain **encrypted DPAPI envelopes**, not plaintext Google
  JSON. Encryption uses CurrentUser under LocalSystem, with UI forbidden and
  application entropy; machine-wide DPAPI is never selected. Decryption must
  succeed under that same machine/identity. The enrollment helper verifies an
  encryption/decryption round trip before publishing each file.
- Refresh uses an exclusive native `LockFileEx` lock plus the existing thread
  lock. Only encrypted bytes are written to a new private temporary file, flushed,
  then replaced by a same-directory handle-based rename. Failed pre-rename writes
  remove only the newly created temporary file, preserving the original token.
  Existing credentials are never overwritten by enrollment.
- This protects active secret files at rest; it does **not** establish that the
  entire D: volume or old plaintext copies/backups are encrypted. Before placing
  provisioning copies on disk, the administrator must verify an encrypted staging
  volume (for example BitLocker) and its recovery policy. Do not stage plaintext
  copies on an unencrypted drive. Keep all original private authorization material
  secure; no script automatically deletes or overwrites it.
- Authorize the intended `jobmitra@gmail.com` account using the existing installed
  OAuth client and **only** `https://www.googleapis.com/auth/gmail.send`, with a
  refresh token. Client ID/secret, token URI and scope must match. The administrator
  must verify the authorized account; send-only scope cannot inspect a Gmail
  profile to prove the configured From account. Google may require renewed consent
  or production consent-screen settings. External Testing refresh tokens can
  expire after seven days. Do not add read/mailbox scopes to work around this.
- Allow existing outbound HTTPS access to Google's OAuth/Gmail endpoints; no
  inbound internet exposure or firewall changes are part of this feature.

DPAPI behavior follows [CryptProtectData](https://learn.microsoft.com/en-us/windows/win32/api/dpapi/nf-dpapi-cryptprotectdata)
and [CryptUnprotectData](https://learn.microsoft.com/en-us/windows/win32/api/dpapi/nf-dpapi-cryptunprotectdata).
See Google's [refresh token expiration rules](https://developers.google.com/identity/protocols/oauth2#expiration).

## Deployment — after a separately approved push

This feature is initially a **local commit only**. Do not expect Windows to pull
it until the user separately approves its GitHub push. Run these commands only
after that push, in Administrator PowerShell. Stop if the branch is wrong or local
tracked changes exist; do not reset, clean or overwrite private `.env` files.

```powershell
$ErrorActionPreference = 'Stop'
$repo = 'C:\Users\PC\Documents\jobmitra-saas\jobmitra-sop-saas'
Set-Location $repo
git status -sb
if ((git branch --show-current).Trim() -ne 'feature/unified-workspace-v12') { throw 'Wrong branch' }
git diff --quiet
if ($LASTEXITCODE -ne 0) { throw 'Tracked changes exist' }
git diff --cached --quiet
if ($LASTEXITCODE -ne 0) { throw 'Staged changes exist' }
Stop-Service JobmitraV12
(Get-Service JobmitraV12).WaitForStatus('Stopped', [TimeSpan]::FromSeconds(30))
git pull --ff-only origin feature/unified-workspace-v12
if ($LASTEXITCODE -ne 0) { throw 'Pull failed; keep service stopped' }
uv sync --locked
if ($LASTEXITCODE -ne 0) { throw 'Sync failed; keep service stopped' }
git rev-parse HEAD
Get-CimInstance Win32_Service -Filter "Name='JobmitraV12'" |
    Select-Object Name,State,StartName
$p = Get-ItemProperty 'HKLM:\SYSTEM\CurrentControlSet\Services\JobmitraV12\Parameters'
$p | Select-Object Application,AppDirectory
```

Use the private ENV file actually loaded by NSSM (previously the checkout `.env`).
Preserve all PostgreSQL/storage/security settings and the verified office subnet.
Add/update these values, initially leaving Gmail disabled:

```dotenv
JOBMITRA_GMAIL_ENABLED=false
JOBMITRA_GMAIL_DEPLOYMENT=windows_office
JOBMITRA_GMAIL_MODE=live
JOBMITRA_GMAIL_SENDER=jobmitra@gmail.com
JOBMITRA_GMAIL_CREDENTIALS_FILE=D:/JobmitraData/secrets/gmail/gmail_credentials.json
JOBMITRA_GMAIL_TOKEN_FILE=D:/JobmitraData/secrets/gmail/gmail_token.json
JOBMITRA_GMAIL_TEST_RECIPIENT=pooja.jobmitra@gmail.com
JOBMITRA_GMAIL_TEST_JOB_IDS=
```

Office mode also requires existing `JOBMITRA_OFFICE_LAN_ENABLED=true`,
`JOBMITRA_UNIFIED_V12_LOCAL_DIRECT_EDITING=false`, approved CIDRs/Hosts, and the
existing ATS/V12/PostgreSQL flags. NSSM/machine environment overrides `.env`;
privately review overrides if editing the file has no effect. Never dump tokens
or the complete service environment to a report.

## Private folders and enrollment

First verify D: exists, is NTFS, and is an approved encrypted staging volume before
copying any plaintext authorization files. These commands do not enable BitLocker
or change recovery keys. If verification is unavailable or fails, stop enrollment
and have the administrator provide verified encrypted staging.

```powershell
if ((Get-Volume -DriveLetter D).FileSystem -ne 'NTFS') { throw 'D: must be NTFS' }
$disk = Get-BitLockerVolume -MountPoint 'D:'
if ($disk.ProtectionStatus -ne 'On' -or $disk.VolumeStatus -ne 'FullyEncrypted') {
    throw 'Verify encrypted staging before copying plaintext OAuth files'
}
$svc = Get-CimInstance Win32_Service -Filter "Name='JobmitraV12'"
if ($svc.StartName -notin @('LocalSystem','NT AUTHORITY\SYSTEM')) { throw 'LocalSystem required' }

function Set-GmailPrivateAcl([string]$path) {
    $item = Get-Item -LiteralPath $path -Force
    if ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) { throw 'Reparse point refused' }
    $parent = if ($item.PSIsContainer) { $item } else { $item.Directory }
    while ($null -ne $parent) {
        if ($parent.Attributes -band [IO.FileAttributes]::ReparsePoint) { throw 'Reparse ancestor refused' }
        $parent = $parent.Parent
    }
    $acl = if ($item.PSIsContainer) {
        [System.Security.AccessControl.DirectorySecurity]::new()
    } else { [System.Security.AccessControl.FileSecurity]::new() }
    $acl.SetAccessRuleProtection($true, $false)
    $inherit = if ($item.PSIsContainer) {
        [Security.AccessControl.InheritanceFlags]'ContainerInherit,ObjectInherit'
    } else { [Security.AccessControl.InheritanceFlags]::None }
    foreach ($sid in @('S-1-5-18','S-1-5-32-544')) {
        $identity = [System.Security.Principal.SecurityIdentifier]::new($sid)
        $rule = [System.Security.AccessControl.FileSystemAccessRule]::new(
            $identity, [Security.AccessControl.FileSystemRights]::FullControl,
            $inherit, [Security.AccessControl.PropagationFlags]::None,
            [Security.AccessControl.AccessControlType]::Allow)
        $acl.AddAccessRule($rule)
    }
    Set-Acl -LiteralPath $path -AclObject $acl
    & icacls.exe $path /setowner '*S-1-5-18'
    if ($LASTEXITCODE -ne 0) { throw 'Could not set SYSTEM ownership' }
}
foreach ($path in @('D:\JobmitraData\secrets\gmail','D:\JobmitraData\secrets\gmail-enrollment')) {
    if (-not (Test-Path -LiteralPath $path)) { New-Item -ItemType Directory -Path $path | Out-Null }
    Set-GmailPrivateAcl $path
}
```

Using the administrator's approved secure transfer, place the matching original
Google JSON copies at `gmail-enrollment\client.json` and `gmail-enrollment\token.json`.
Keep original backups secure. Do not place them at the final configured paths: the
helper refuses plaintext runtime files and refuses to overwrite existing targets.
Protect both staging files explicitly (inherited ACLs alone are rejected):

```powershell
Set-GmailPrivateAcl 'D:\JobmitraData\secrets\gmail-enrollment\client.json'
Set-GmailPrivateAcl 'D:\JobmitraData\secrets\gmail-enrollment\token.json'
```

Run enrollment using a unique built-in scheduled task under the **actual LocalSystem
identity**, rather than an interactive Administrator. This does not modify NSSM.
The helper never connects to PostgreSQL or sends email. Default execution is a
read-only decrypt/ACL/scope check; `--provision` explicitly creates encrypted files.

```powershell
function Invoke-GmailSystemCheck([string]$extraArgs) {
    $task = 'Jobmitra-Gmail-Setup-' + [guid]::NewGuid().ToString('N')
    $python = Join-Path $repo '.venv\Scripts\python.exe'
    $script = Join-Path $repo 'scripts\protect_windows_gmail.py'
    $action = New-ScheduledTaskAction -Execute $python -WorkingDirectory $repo `
        -Argument ('-B "' + $script + '" ' + $extraArgs)
    $principal = New-ScheduledTaskPrincipal -UserId 'SYSTEM' -LogonType ServiceAccount -RunLevel Highest
    Register-ScheduledTask -TaskName $task -Action $action -Principal $principal | Out-Null
    Start-ScheduledTask -TaskName $task
    $deadline = (Get-Date).AddSeconds(60)
    do {
        Start-Sleep -Seconds 1
        $state = (Get-ScheduledTask -TaskName $task).State
        $info = Get-ScheduledTaskInfo -TaskName $task
        if ((Get-Date) -gt $deadline) { throw "Task still pending: $task; inspect before retrying" }
    } until ($state -ne 'Running' -and $info.LastRunTime.Year -gt 2000 -and $info.LastTaskResult -ne 267011)
    if ($info.LastTaskResult -ne 0) { throw "LocalSystem Gmail check failed: $task; sending stays disabled" }
    Unregister-ScheduledTask -TaskName $task -Confirm:$false
}
Invoke-GmailSystemCheck '--provision --credentials-source "D:\JobmitraData\secrets\gmail-enrollment\client.json" --token-source "D:\JobmitraData\secrets\gmail-enrollment\token.json"'
Invoke-GmailSystemCheck ''
# Optional explicit OAuth validity/refresh check: may contact Google and persist
# an encrypted refreshed token, but never sends email or changes PostgreSQL.
Invoke-GmailSystemCheck '--refresh-check'
```

The helper intentionally leaves source files intact. Resolve their secure retention
with the administrator; do not leave plaintext copies in ordinary folders, Git or
unprotected backups. If partial enrollment fails, inspect the encrypted outputs and
retained sources; do not blindly overwrite or delete credentials to retry.

## Activation and checks

Only after native LocalSystem checks pass, change **only**
`JOBMITRA_GMAIL_ENABLED=true` in the private service ENV file, then:

```powershell
Start-Service JobmitraV12
(Get-Service JobmitraV12).WaitForStatus('Running', [TimeSpan]::FromSeconds(30))
Invoke-RestMethod 'http://192.168.1.51:8002/health/ready'
Invoke-RestMethod 'http://192.168.1.51:8002/api/v12/gmail/status'
```

Expect `Gmail Connected`, `enabled: true`, `mode: live`, `deployment: windows_office`.
The status check may refresh an expired token but never sends an email. Review a
selected candidate's recipient and change candidates to confirm the displayed
registered address changes. Do not click Send Email during deployment validation.
If Gmail fails, its sanitized status explains configuration/reconnect requirements;
recruitment remains available. Keep sending disabled until the cause is resolved.

No PostgreSQL migration, NSSM identity change, broader scopes or new individual
login is required. Native Windows DPAPI, NTFS, lock/rename, restart persistence and
LocalSystem refresh still require verification on the target Windows machine.
Mac simulations are not native Windows results, and no live email test is included.

Focused verification on Mac: 94 Python tests passed (Windows simulations and Mac
Gmail regressions), with 17 local-PostgreSQL parameterizations excluded; six Gmail
JavaScript checks passed. Ruff, syntax, formatting and generated-source checks
passed. Tests used isolated synthetic stores and mocked Gmail responses; they did
not access office records, send real email or verify native Windows APIs.
