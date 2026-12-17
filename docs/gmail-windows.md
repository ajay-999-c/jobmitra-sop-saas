# Windows Gmail enrollment without full-drive encryption

> For `jobs@jobmitra.com` on `feature/gmail-inbox`, follow [shared Gmail activation](gmail-inbox/oauth.md). It supersedes the historical account and send-only instructions below.

For the current `hr@jobmitra.com` account and `JobmitraV12Performance` service,
follow [HR Gmail activation](gmail-windows-hr.md), including the explicitly selected
`plaintext_json` option that uses existing protected JSON files without enrollment.
This page describes DPAPI, which remains the default. The consolidated installer below
hardcodes the historical `jobmitra@gmail.com` account and must not be used to
enroll the HR account. The manual examples below retain that historical account.

Use the existing LocalSystem-only Gmail implementation. No application change,
BitLocker enablement, PostgreSQL migration or test email is needed for this procedure.
It reads existing files in memory and creates **new DPAPI-encrypted runtime files**.
It never deletes, moves or overwrites the original credential/token files.

`Get-BitLockerVolume` error `0x80041003` is a provider access denial, not evidence
that a volume is encrypted or unencrypted. A missing `manage-bde` command also does
not establish encryption status. Neither is a blocker for DPAPI file encryption.
The earlier encrypted-staging requirement applied to creating additional plaintext
copies. This procedure creates no plaintext staging files or plaintext temporary
files. Do not create an extra staging directory or copy secrets into it.

DPAPI protects the new runtime files; it does **not** retroactively encrypt old
plaintext originals. Those originals remain protected by NTFS permissions and
must stay private. Secure archival, deletion or in-place conversion of originals
requires a separate decision; none is performed here.

Manual Uvicorn under an Administrator is not LocalSystem. The message
`Windows Gmail requires the NSSM LocalSystem identity` is expected from that
identity and must not be bypassed. Run checks under the service identity below.

## Consolidated Administrator setup (historical sender only)

Use the complete [setup_windows_gmail.ps1](../scripts/setup_windows_gmail.ps1)
instead of executing the manual blocks below as well. It wraps the existing
`protect_windows_gmail.py` helper; no application/storage policy is changed.
Copy the reviewed script into the Windows checkout's `scripts` directory if this
local checkpoint has not yet been pushed. Open **Windows PowerShell 5.1 as
Administrator**, then run:

```powershell
powershell.exe -NoProfile -File "C:\Users\PC\Documents\jobmitra-saas\jobmitra-sop-saas\scripts\setup_windows_gmail.ps1"
```

The defaults match the confirmed `JobmitraV12` service, checkout, original JSON
sources, `D:\JobmitraData\secrets\gmail` directory and
`http://192.168.1.51:8002`. If the office server IP changed, supply
`-ServiceOrigin 'http://ACTUAL-OFFICE-IP:8002'`. The origin must resolve only to
this Windows server and use the NSSM port. Existing Office LAN CIDRs/host settings
must already permit this direct origin. The script does not change them. Do not
disable execution policy, signature requirements or antivirus to run it; use the
organization's approved script distribution/signing process if required.

The script:

1. Confirms elevated Administrator, NSSM LocalSystem identity and this checkout's
   actual `.venv\Scripts\python.exe`. It serializes setup runs and stops only
   `JobmitraV12`, refusing an unrelated listener on its port.
2. Resolves the actual NSSM `--env-file` (or checkout `.env`). Gmail settings in
   NSSM/machine environment cause a safe stop: reconcile those privately first
   rather than editing an ineffective ENV file. Other service overrides are
   reproduced under LocalSystem. Only Gmail ENV settings change; an independent
   dotenv comparison verifies all other effective file settings remain unchanged.
3. Checks the Google runtime imports in the service interpreter, uses
   `uv sync --locked` if imports are missing, and runs `uv pip check` when uv is
   available. It displays no raw installer/ENV output. No `google-auth-oauthlib`
   dependency is needed to use an existing refresh token.
4. Keeps Gmail disabled while pinning/validating NTFS paths against reparse and
   hard-link substitution, changing the Gmail directory and source files to
   protected SYSTEM/Admins-only ACLs with SYSTEM ownership, and comparing source
   SHA-256 hashes. No source JSON is rewritten, deleted, moved or printed.
5. Runs the existing enrollment helper in a one-time LocalSystem scheduled task.
   New outputs are `gmail_credentials.dpapi.json` and `gmail_token.dpapi.json` in
   the same private Gmail directory. DPAPI is CurrentUser under SYSTEM, never
   machine-wide. Existing encrypted outputs are decrypted and validated, never
   overwritten by enrollment; a retry can fill only a missing compatible output.
6. Checks OAuth client/token compatibility and send-only scope, exercises secure
   encrypted persistence with a new disposable probe, then **forces an OAuth token
   refresh** without calling Gmail send. Normal refresh can atomically update the
   managed encrypted runtime token. A newly encrypted recovery file is retained
   if a refreshed token cannot be persisted; originals remain byte-identical.
7. Only after all checks pass, enables `windows_office`/`live`, clears test-recipient
   redirection, starts NSSM and verifies `/health/ready`, `/api/ats-v2/health` and
   `/api/v12/gmail/status`. It verifies the listener is a LocalSystem descendant of
   this NSSM service. The configured office PostgreSQL target is verified without
   connecting during enrollment; health/startup perform existing read-only checks.

No email is sent, no database record is changed, and no BitLocker/full-drive
encryption check is required. During the final service restart the application
becomes available to office users, so coordinate a brief maintenance window and
avoid user submissions until setup reports PASS.

On a mandatory-check failure, the script attempts to leave Gmail disabled and
the service stopped. It reports if disabling the ENV failed, retains credentials
and any encrypted outputs/recovery files, and never restores over a credential.
Sanitized reports live under `D:\JobmitraData\secrets\gmail\setup-<random>\result.json`;
only stage/type/error codes are included. A failed task named
`Jobmitra-Gmail-Setup-<random>` is retained for inspection; successful tasks are
removed. Do not delete encrypted recovery files or rerun blindly after a forced
termination during refresh. If a report names a recovery file, review/recover its
token securely before retrying; automatic token rollback is intentionally absent.

**Remaining manual trust requirements:** the operator must confirm the source
pair (and any existing encrypted output) was authorized as `jobmitra@gmail.com`.
The existing `gmail.send` scope cannot independently read the Google account
profile. A successful refresh proves the token works, not which human owns it.
OAuth token-endpoint access, Task Scheduler, an already valid Office LAN policy,
the existing office schema and a trusted NSSM checkout are required. Recruiter
assignment is not authentication: live sending remains available to verified
direct Office LAN users under the existing shared-access policy, without verified
individual employee identity. Administrators/code/configuration editors remain
trusted; DPAPI does not protect against a compromised LocalSystem process.

### Previously exposed plaintext sources

The confirmed inherited user read/modify permissions mean the refresh token could
have been copied **or replaced**. This is potential exposure, not proof of theft;
ACL repair/DPAPI enrollment cannot revoke previously copied tokens. Review Google
account activity, revoke the exposed OAuth authorization and reauthorize the
intended account; review/replace exposed client material as appropriate. Revoking
a Google grant can invalidate other clients/tokens for the same project: coordinate
the change. See [Google's OAuth security guidance](https://developers.google.com/identity/protocols/oauth2/resources/best-practices)
and [revocation behavior](https://developers.google.com/identity/protocols/oauth2/web-server#tokenrevoke).

If rotating before enrollment, preserve the original files and put the new trusted
pair under distinct `.json` filenames in the same private Gmail directory, then
pass `-SourceClient` and `-SourceToken`. The script also protects/hash-checks the two
original filenames. It does not accept a mismatched existing encrypted pair or
replace it with a rotated pair; that needs a separately reviewed rotation procedure.

Retained originals remain plaintext with restricted ACLs; DPAPI encrypts only the
new runtime/recovery files. Keep originals out of Git, ordinary-user backups and
shared/cloud folders. Arrange separately approved encrypted archival/minimal
retention and eventual secure disposal; this script does neither. DPAPI remains
bound to the encrypting identity/machine, so do not assume copying encrypted files
to another server is sufficient recovery. See [Microsoft DPAPI behavior](https://learn.microsoft.com/en-us/windows/win32/api/dpapi/nf-dpapi-cryptprotectdata).

Verification: focused Mac simulations cover non-overwriting complete/partial
enrollment, mismatch rejection, unchanged raw sources, forced refresh, encrypted
recovery and sanitized errors. PowerShell parsing, pure ENV conversion and embedded
C# compilation are checked without calling Windows APIs. Native Windows 5.1 ACL,
DPAPI, Task Scheduler and NSSM execution remain to be verified on the office server.

## 1. Stop the service and verify its actual interpreter

Run all blocks in one Administrator PowerShell session. This runbook assumes the
previously confirmed checkout-root `.env`. If NSSM selects another ENV file or has
service-specific `JOBMITRA_` overrides, match the helper environment before
proceeding; do not silently test another configuration or publish secret values.

```powershell
$ErrorActionPreference = 'Stop'
$repo = 'C:\Users\PC\Documents\jobmitra-saas\jobmitra-sop-saas'
Set-Location $repo
$port = 8002 # Match the port in the browser URL.
Get-CimInstance Win32_Service -Filter "Name='JobmitraV12'" |
    Select-Object Name,State,StartName,ProcessId
Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue |
    Select-Object -ExpandProperty OwningProcess -Unique | ForEach-Object {
        $proc = Get-CimInstance Win32_Process -Filter "ProcessId=$_"
        $sid = (Invoke-CimMethod -InputObject $proc -MethodName GetOwnerSid).Sid
        [pscustomobject]@{Port=$port;PID=$proc.ProcessId;ParentPID=$proc.ParentProcessId;
            Executable=$proc.ExecutablePath;SID=$sid}
    }
Stop-Service JobmitraV12
(Get-Service JobmitraV12).WaitForStatus('Stopped', [TimeSpan]::FromSeconds(30))
$svc = Get-CimInstance Win32_Service -Filter "Name='JobmitraV12'"
if ($svc.StartName -notin @('LocalSystem','NT AUTHORITY\SYSTEM')) { throw 'LocalSystem required' }
$p = Get-ItemProperty 'HKLM:\SYSTEM\CurrentControlSet\Services\JobmitraV12\Parameters'
$p | Select-Object Application,AppDirectory
$python = $p.Application
if ([IO.Path]::GetFullPath($python) -ne [IO.Path]::GetFullPath((Join-Path $repo '.venv\Scripts\python.exe'))) {
    throw 'NSSM uses another interpreter; stop and match its environment'
}
```

The listener SID must be `S-1-5-18` for live Gmail. NSSM's reported PID may be its
wrapper, not the Python listener. If the UI is served by a confirmed manually
started Python process, stop that instance with Ctrl+C in its original console
before starting NSSM. Do not terminate unrelated Python processes or weaken the
identity check. If the listener already reports SYSTEM but the UI still reports
another identity, retain the browser URL and process rows for investigation.

Keep `JOBMITRA_GMAIL_ENABLED=false` in the actual private ENV file while enrolling.
Retain the existing PostgreSQL and Office LAN settings. Do not print the ENV file.

## 2. Verify dependencies in that interpreter

The locked project dependencies include `google-api-python-client`, `google-auth`,
`google-auth-httplib2`, and transitive `httplib2`. Package names differ from their
Python import names. Do not install the unrelated package named `google`.

The reported manual install command includes the required Google runtime packages,
but does not prove which Python environment received them. `google-auth-oauthlib`
is not imported by Jobmitra's runtime and is not required to use an existing refresh
token. `uv sync --locked` restores the reviewed runtime dependencies and may remove
that undeclared optional authorization-tool package. Check the actual NSSM Python
instead of repeatedly installing packages into the interactive shell environment.

Repository verification: `uv lock --check` passed and all four imports passed on
Mac at their locked versions. This does not verify the Windows environment. The
LocalSystem identity message is separate from a missing-package error.

```powershell
& $python -c "import sys,googleapiclient.discovery,google.auth,google_auth_httplib2,httplib2; from importlib.metadata import version; print(sys.executable); print({n:version(n) for n in ['google-api-python-client','google-auth','google-auth-httplib2','httplib2']})"
if ($LASTEXITCODE -ne 0) {
    uv sync --locked --python "$python"
    if ($LASTEXITCODE -ne 0) { throw 'Dependency sync failed; keep service stopped' }
    & $python -c "import googleapiclient.discovery,google.auth,google_auth_httplib2,httplib2; print('Gmail imports PASS')"
    if ($LASTEXITCODE -ne 0) { throw 'Imports still fail; retain sanitized error lines' }
}
uv pip check --python "$python"
if ($LASTEXITCODE -ne 0) { throw 'Installed dependencies conflict' }
```

This imports libraries only: no OAuth refresh, Gmail send or PostgreSQL connection.
The LocalSystem import check in step 5 also tests service-identity access.

## 3. Classify the existing files without displaying their contents

A DPAPI envelope label is a structural indication, not proof of successful
LocalSystem decryption. The native read-only helper supplies that proof later.
This block prints only the filename and classification, never field values, tokens,
client secrets, payloads or raw exception messages.

```powershell
$root = 'D:\JobmitraData\secrets\gmail'
$originalClient = Join-Path $root 'gmail_credentials.json'
$originalToken = Join-Path $root 'gmail_token.json'
foreach ($file in @($originalClient,$originalToken)) {
    $kind = 'Unknown JSON; stop and inspect privately'
    try {
        $doc = Get-Content -LiteralPath $file -Raw -ErrorAction Stop | ConvertFrom-Json -ErrorAction Stop
        if ($doc.format -eq 'jobmitra-gmail-dpapi-current-user-v1' -and $doc.payload -is [string]) {
            [void][Convert]::FromBase64String($doc.payload)
            $kind = 'DPAPI envelope; LocalSystem decryption not yet verified'
        } elseif ($null -ne $doc.installed -and $doc.installed.client_id) {
            $kind = 'Plaintext installed-app OAuth client'
        } elseif ($doc.refresh_token -and $doc.token_uri) {
            $kind = 'Plaintext OAuth token'
        }
    } catch {
        $kind = 'Unreadable or invalid JSON; no contents displayed'
    }
    [pscustomobject]@{File=[IO.Path]::GetFileName($file);Classification=$kind}
    $doc = $null
}
```

- If both are DPAPI envelopes, keep the existing configured paths and run the
  read-only LocalSystem check in step 5. Do not enroll again. Failed decryption
  needs investigation of identity/machine/envelope integrity; never switch to
  machine-wide DPAPI or permit Administrator runtime access as a workaround.
- If both are the expected plaintext client/token, use new filenames in step 4.
- If the pair is mixed, unknown or unreadable, stop before provisioning. File
  existence alone does not prove valid OAuth authorization or encryption.

## 4. Protect NTFS permissions and select new encrypted output files

Verify D: is NTFS. Keep the existing folder and original files; change only their
access permissions if needed. These protected ACLs allow SYSTEM and Administrators,
not Everyone. The native helper independently checks ownership, ACLs, links and
junctions. No resume/proposal directories are touched.

```powershell
if ((Get-Volume -DriveLetter D).FileSystem -ne 'NTFS') { throw 'Local NTFS required' }
function Set-GmailPrivateAcl([string]$path) {
    $item = Get-Item -LiteralPath $path -Force
    $parent = if ($item.PSIsContainer) { $item } else { $item.Directory }
    while ($null -ne $parent) {
        if ($parent.Attributes -band [IO.FileAttributes]::ReparsePoint) { throw 'Reparse ancestor refused' }
        $parent = $parent.Parent
    }
    if ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) { throw 'Reparse point refused' }
    $acl = if ($item.PSIsContainer) {
        [System.Security.AccessControl.DirectorySecurity]::new()
    } else { [System.Security.AccessControl.FileSecurity]::new() }
    $acl.SetAccessRuleProtection($true, $false)
    $inherit = if ($item.PSIsContainer) {
        [Security.AccessControl.InheritanceFlags]'ContainerInherit,ObjectInherit'
    } else { [Security.AccessControl.InheritanceFlags]::None }
    foreach ($sid in @('S-1-5-18','S-1-5-32-544')) {
        $rule = [System.Security.AccessControl.FileSystemAccessRule]::new(
            [System.Security.Principal.SecurityIdentifier]::new($sid),
            [Security.AccessControl.FileSystemRights]::FullControl, $inherit,
            [Security.AccessControl.PropagationFlags]::None,
            [Security.AccessControl.AccessControlType]::Allow)
        $acl.AddAccessRule($rule)
    }
    Set-Acl -LiteralPath $path -AclObject $acl
    & icacls.exe $path /setowner '*S-1-5-18'
    if ($LASTEXITCODE -ne 0) { throw 'SYSTEM ownership failed' }
}
Set-GmailPrivateAcl $root
Set-GmailPrivateAcl $originalClient
Set-GmailPrivateAcl $originalToken
```

For a plaintext source pair, update only Gmail settings in the private service
`.env`. The `.dpapi.json` outputs must not already exist; do not replace them.
For an already-encrypted pair, retain its existing path settings instead.

```dotenv
JOBMITRA_GMAIL_ENABLED=false
JOBMITRA_GMAIL_DEPLOYMENT=windows_office
JOBMITRA_GMAIL_MODE=live
JOBMITRA_GMAIL_SENDER=jobmitra@gmail.com
JOBMITRA_GMAIL_CREDENTIALS_FILE=D:/JobmitraData/secrets/gmail/gmail_credentials.dpapi.json
JOBMITRA_GMAIL_TOKEN_FILE=D:/JobmitraData/secrets/gmail/gmail_token.dpapi.json
JOBMITRA_GMAIL_TEST_RECIPIENT=
JOBMITRA_GMAIL_TEST_JOB_IDS=
```

Keep existing `JOBMITRA_OFFICE_LAN_ENABLED=true`,
`JOBMITRA_UNIFIED_V12_LOCAL_DIRECT_EDITING=false`, verified CIDRs/Hosts and V12
backend flags. Never overwrite the ENV file with an example or change PostgreSQL.

## 5. Run the existing helper under LocalSystem

This built-in scheduled task uses the NSSM Python and LocalSystem identity. It
creates no persistent service, performs no database operation and sends no email.
A nonzero result stops the procedure. No credential contents enter task arguments.

```powershell
function Invoke-LocalSystemPython([string]$arguments) {
    $task = 'Jobmitra-Gmail-Check-' + [guid]::NewGuid().ToString('N')
    $action = New-ScheduledTaskAction -Execute $python -WorkingDirectory $repo -Argument ('-B ' + $arguments)
    $principal = New-ScheduledTaskPrincipal -UserId 'SYSTEM' -LogonType ServiceAccount -RunLevel Highest
    Register-ScheduledTask -TaskName $task -Action $action -Principal $principal | Out-Null
    Start-ScheduledTask -TaskName $task
    $deadline = (Get-Date).AddSeconds(60)
    do {
        Start-Sleep -Seconds 1
        $state = (Get-ScheduledTask -TaskName $task).State
        $info = Get-ScheduledTaskInfo -TaskName $task
        if ((Get-Date) -gt $deadline) { throw "Task pending: $task; inspect before retrying" }
    } until ($state -ne 'Running' -and $info.LastRunTime.Year -gt 2000 -and $info.LastTaskResult -ne 267011)
    if ($info.LastTaskResult -ne 0) { throw "LocalSystem check failed: $task; keep Gmail disabled" }
    Unregister-ScheduledTask -TaskName $task -Confirm:$false
    'LocalSystem check PASS'
}
Invoke-LocalSystemPython '-c "import googleapiclient.discovery,google.auth,google_auth_httplib2,httplib2"'
```

Only for the plaintext pair, create new encrypted siblings. This explicitly reads
originals in memory and calls DPAPI; no new plaintext disk copy is created:

```powershell
if ((Test-Path (Join-Path $root 'gmail_credentials.dpapi.json')) -or
    (Test-Path (Join-Path $root 'gmail_token.dpapi.json'))) {
    throw 'Encrypted output already exists; inspect, never overwrite'
}
Invoke-LocalSystemPython '"scripts\protect_windows_gmail.py" --provision --credentials-source "D:\JobmitraData\secrets\gmail\gmail_credentials.json" --token-source "D:\JobmitraData\secrets\gmail\gmail_token.json"'
```

For either branch, check the configured encrypted pair without refreshing or
writing it:

```powershell
Invoke-LocalSystemPython '"scripts\protect_windows_gmail.py"'
```

Success verifies actual LocalSystem decryption, private NTFS files and the matching
installed-app/send-only OAuth pair. A `.json` name or envelope marker alone does
not provide this verification. Original plaintext inputs remain byte-identical.

Optional, explicit credential validity/refresh check (never sends email):

```powershell
Invoke-LocalSystemPython '"scripts\protect_windows_gmail.py" --refresh-check'
```

`--refresh-check` may contact Google and update the configured encrypted **runtime**
token if expired; it does not force a refresh of a valid token. Skip it when zero
writes to an already-encrypted runtime token are required. It never modifies the
plaintext source files. Ordinary automatic refresh remains supported by the app.

## 6. Activate the NSSM application, not Administrator Uvicorn

After checks pass, set `JOBMITRA_GMAIL_ENABLED=true` in the private service ENV,
then start the existing service:

```powershell
Start-Service JobmitraV12
(Get-Service JobmitraV12).WaitForStatus('Running', [TimeSpan]::FromSeconds(30))
Invoke-RestMethod 'http://192.168.1.51:8002/health/ready'
Invoke-RestMethod 'http://192.168.1.51:8002/api/v12/gmail/status'
```

Expect `Gmail Connected`, `enabled=true`, `mode=live`, `deployment=windows_office`.
Status may refresh an expired runtime token; it never sends email. Live mode uses
the [reviewed recipient list](gmail-recipients.md), defaulting to the selected
candidate or selected JD company contact for its template. Test-recipient
redirection is not enabled. Do not click Send Email during verification.

Office LAN remains shared network authorization, not an authenticated employee
identity. Recruiter assignment never authorizes sending by itself; history leaves
`sent_by` unset. Clients/Hosts outside the verified allowlist, forwarded headers and
cross-origin mutations remain rejected. The administrator must confirm that the
OAuth account is `jobmitra@gmail.com`; send-only scope cannot read the Gmail profile.
Trust also extends to administrators and anyone able to modify service code/config.

Native Windows DPAPI/ACL/refresh/service checks require results from the actual
machine; Mac simulations are not native verification. Existing mocked Gmail tests
cover side-by-side enrollment/non-overwrite, encrypted persistence, recipient
mapping, Mac compatibility and Office LAN boundaries. No test email or office
record change is necessary for these checks.

References: [DPAPI account/machine scope](https://learn.microsoft.com/en-us/windows/win32/api/dpapi/nf-dpapi-cryptprotectdata),
[WMI access-denied errors](https://learn.microsoft.com/en-us/troubleshoot/windows-server/system-management-components/scenario-guide-troubleshoot-wmi-connectivity-access-issues).
