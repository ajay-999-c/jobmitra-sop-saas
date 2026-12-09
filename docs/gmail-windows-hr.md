# HR Gmail activation — JobmitraV12Performance

Configuration-only procedure. No database migration, test email, NSSM setting change or application patch is required. The Mac integration was verified with the current HR OAuth pair; native Windows enrollment must still be verified on Windows.

Do not run `setup_windows_gmail.ps1` for this account: that installer currently asserts the old `jobmitra@gmail.com` sender. Use the existing, sender-independent `protect_windows_gmail.py` helper below.

## 1. Administrator PowerShell: locate the actual service checkout and ENV

```powershell
$ErrorActionPreference = 'Stop'
$admin = [Security.Principal.WindowsPrincipal]::new([Security.Principal.WindowsIdentity]::GetCurrent())
if (-not $admin.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) { throw 'Run PowerShell as Administrator' }
$serviceName = 'JobmitraV12Performance'
$svc = Get-CimInstance Win32_Service -Filter "Name='$serviceName'"
if (-not $svc -or $svc.StartName -notin @('LocalSystem','NT AUTHORITY\SYSTEM')) { throw 'Expected existing LocalSystem service' }
$p = Get-ItemProperty "HKLM:\SYSTEM\CurrentControlSet\Services\$serviceName\Parameters"
$repo = [IO.Path]::GetFullPath([string]$p.AppDirectory)
$python = Join-Path $repo '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $python)) { throw 'Service virtual environment missing' }
if ([IO.Path]::GetFullPath([string]$p.Application) -ne $python) { throw 'Inspect actual service Python before continuing; do not alter NSSM' }
# Stop rather than accidentally ignore service/machine ENV precedence.
foreach ($name in @('AppEnvironment','AppEnvironmentExtra')) {
    $prop = $p.PSObject.Properties[$name]
    if ($prop) {
        foreach ($entry in @($prop.Value)) {
            if ($entry -match '^JOBMITRA_') { throw 'NSSM has JOBMITRA overrides: reconcile effective settings before continuing; no values printed' }
        }
    }
}
foreach ($target in @([EnvironmentVariableTarget]::Machine,[EnvironmentVariableTarget]::Process)) {
    foreach ($key in [Environment]::GetEnvironmentVariables($target).Keys) {
        if ([string]$key -like 'JOBMITRA_*') { throw 'Inherited JOBMITRA override found; reconcile before continuing; no values printed' }
    }
}
$m = [regex]::Match([string]$p.AppParameters, '--env-file(?:=|\s+)(?:"([^"]+)"|([^\s]+))')
$envFile = if ($m.Success) { if ($m.Groups[1].Success) { $m.Groups[1].Value } else { $m.Groups[2].Value } } else { '.env' }
if (-not [IO.Path]::IsPathRooted($envFile)) { $envFile = Join-Path $repo $envFile }
$envFile = [IO.Path]::GetFullPath($envFile)
if (-not (Test-Path -LiteralPath $envFile)) { throw 'Actual service ENV missing' }
if ($envFile.Contains("'") -or $envFile.Contains('"') -or $envFile.Contains("`r") -or $envFile.Contains("`n")) { throw 'Review unusual ENV path before continuing' }
Set-Location -LiteralPath $repo
git status --short
git branch --show-current
git rev-parse HEAD
```

The application code verified on Mac is `c461fd0a081923cf71f5c9278bbbb13a3767cb3a` on `feature/performance-optimization`. The HR integration required private configuration changes; subsequent documentation-only checkpoints can be pulled normally. If Windows already has that code, skip Git updating. If updating is necessary, stop on uncommitted tracked changes, then use a normal fast-forward; never reset or clean:

```powershell
Stop-Service $serviceName
(Get-Service $serviceName).WaitForStatus('Stopped',[TimeSpan]::FromSeconds(30))
git fetch origin
if ($LASTEXITCODE -ne 0) { throw 'Fetch failed' }
git switch feature/performance-optimization
if ($LASTEXITCODE -ne 0) { throw 'Branch switch failed; inspect without resetting' }
git pull --ff-only origin feature/performance-optimization
if ($LASTEXITCODE -ne 0) { throw 'Fast-forward failed; inspect without resetting' }
```

Even when Git updating is skipped, stop the service before credential configuration:

```powershell
Stop-Service $serviceName
(Get-Service $serviceName).WaitForStatus('Stopped',[TimeSpan]::FromSeconds(30))
& $python -c "import googleapiclient.discovery,google.auth,google_auth_httplib2,httplib2; print('Gmail imports PASS')"
if ($LASTEXITCODE -ne 0) { throw 'Dependency check failed; stop and report the missing import' }
```

Do not reinstall dependencies when this passes. If genuinely missing, restore declared runtime dependencies using `uv sync --locked`, then repeat the import check in `$python`; do not generate a new OAuth grant.

## 2. Securely transfer the already-authorized HR files

Use a trusted private transfer method to copy the current Mac pair from `/Users/mac/.config/jobmitra/gmail/` to **new** Windows source filenames:

- `D:\JobmitraData\secrets\gmail\gmail_credentials.hr.source.json`
- `D:\JobmitraData\secrets\gmail\gmail_token.hr.source.json`

Do not overwrite previous plaintext or DPAPI files. Do not paste contents into chat, terminals, Git or logs. These are the existing HR grant, not newly generated credentials.

Set only the following entries in the actual private service ENV; remove duplicate definitions of these keys. Leave PostgreSQL, Office LAN allowlists, document paths, NSSM and all unrelated settings intact:

```powershell
notepad.exe $envFile
```

```dotenv
JOBMITRA_GMAIL_ENABLED=false
JOBMITRA_GMAIL_DEPLOYMENT=windows_office
JOBMITRA_GMAIL_MODE=live
JOBMITRA_GMAIL_SENDER=hr@jobmitra.com
JOBMITRA_GMAIL_CREDENTIALS_FILE=D:/JobmitraData/secrets/gmail/gmail_credentials.hr.dpapi.json
JOBMITRA_GMAIL_TOKEN_FILE=D:/JobmitraData/secrets/gmail/gmail_token.hr.dpapi.json
JOBMITRA_GMAIL_TEST_RECIPIENT=
JOBMITRA_GMAIL_TEST_JOB_IDS=
```

Keep existing `JOBMITRA_OFFICE_LAN_ENABLED=true`, verified office CIDRs/Hosts, `JOBMITRA_UNIFIED_V12_LOCAL_DIRECT_EDITING=false`, and the original PostgreSQL backend/database/schema flags. Do not copy the Mac ENV onto Windows.

## 3. Apply the existing protected NTFS policy to the HR sources

This is the same ACL procedure used by the existing Windows runbook. No Everyone or ordinary-user access is granted. It does not recursively alter other documents.

```powershell
$root = 'D:\JobmitraData\secrets\gmail'
$sourceClient = Join-Path $root 'gmail_credentials.hr.source.json'
$sourceToken = Join-Path $root 'gmail_token.hr.source.json'
$destClient = Join-Path $root 'gmail_credentials.hr.dpapi.json'
$destToken = Join-Path $root 'gmail_token.hr.dpapi.json'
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
    $acl.SetAccessRuleProtection($true,$false)
    $inherit = if ($item.PSIsContainer) {
        [Security.AccessControl.InheritanceFlags]'ContainerInherit,ObjectInherit'
    } else { [Security.AccessControl.InheritanceFlags]::None }
    foreach ($sid in @('S-1-5-18','S-1-5-32-544')) {
        $rule = [System.Security.AccessControl.FileSystemAccessRule]::new(
            [System.Security.Principal.SecurityIdentifier]::new($sid),
            [Security.AccessControl.FileSystemRights]::FullControl,$inherit,
            [Security.AccessControl.PropagationFlags]::None,
            [Security.AccessControl.AccessControlType]::Allow)
        $acl.AddAccessRule($rule)
    }
    Set-Acl -LiteralPath $path -AclObject $acl
    & icacls.exe $path /setowner '*S-1-5-18'
    if ($LASTEXITCODE -ne 0) { throw 'SYSTEM ownership failed' }
}
Set-GmailPrivateAcl $root
Set-GmailPrivateAcl $sourceClient
Set-GmailPrivateAcl $sourceToken
```

Existing protected storage ancestors must also pass native validation. If the helper rejects any ancestor/owner/link/ACL, stop and diagnose that check; do not relax permissions or bypass validation. BitLocker is not required by the existing per-file DPAPI implementation.

## 4. Enroll and verify as LocalSystem — no email

Use Task Scheduler and the existing Python helper. This temporary task has no email-send or database operation. The bootstrap loads the actual service ENV, so a non-default `--env-file` is honored. The preceding override checks prevent silently selecting a different service configuration.

```powershell
$bootstrap = "from dotenv import load_dotenv; load_dotenv(r'$envFile', override=True); import runpy; runpy.run_path(r'scripts\protect_windows_gmail.py', run_name='__main__')"
function Invoke-LocalSystemPython([string]$arguments) {
    $task = 'Jobmitra-HR-Gmail-' + [guid]::NewGuid().ToString('N')
    $action = New-ScheduledTaskAction -Execute $python -WorkingDirectory $repo -Argument ('-B -c "' + $bootstrap + '" ' + $arguments)
    $principal = New-ScheduledTaskPrincipal -UserId 'SYSTEM' -LogonType ServiceAccount -RunLevel Highest
    Register-ScheduledTask -TaskName $task -Action $action -Principal $principal | Out-Null
    Start-ScheduledTask -TaskName $task
    $deadline = (Get-Date).AddSeconds(90)
    do {
        Start-Sleep -Seconds 1
        $state = (Get-ScheduledTask -TaskName $task).State
        $info = Get-ScheduledTaskInfo -TaskName $task
        if ((Get-Date) -gt $deadline) { throw "Task pending: $task; inspect before retrying" }
    } until ($state -ne 'Running' -and $info.LastRunTime.Year -gt 2000 -and $info.LastTaskResult -ne 267011)
    if ($info.LastTaskResult -ne 0) { throw "LocalSystem check failed: $task; keep Gmail disabled; use existing storage diagnostics" }
    Unregister-ScheduledTask -TaskName $task -Confirm:$false
    'LocalSystem check PASS'
}
$hasClient = Test-Path -LiteralPath $destClient
$hasToken = Test-Path -LiteralPath $destToken
if ($hasClient -xor $hasToken) { throw 'Partial enrollment; inspect and preserve both files; do not overwrite or delete' }
if (-not $hasClient -and -not $hasToken) {
    Invoke-LocalSystemPython '--provision --credentials-source "D:\JobmitraData\secrets\gmail\gmail_credentials.hr.source.json" --token-source "D:\JobmitraData\secrets\gmail\gmail_token.hr.source.json"'
}
Invoke-LocalSystemPython ''
Invoke-LocalSystemPython '--refresh-check'
```

The native helper verifies LocalSystem DPAPI decryption, trusted ownership, protected ACLs, matching Desktop OAuth client/token and exactly `gmail.send`. It preserves the sources and refuses to overwrite encrypted destinations. `--refresh-check` refreshes and atomically persists an expired token; it does not force refresh of a valid token and never sends email. Successful refresh alone is not account identification: the supplied pair must be the same HR pair verified on Mac, not an older encrypted grant.

A partial publication or interrupted check requires inspection before retry. Do not delete recovery material or substitute machine-wide DPAPI. The encrypted outputs are bound to this machine's LocalSystem identity; do not copy Mac JSON directly to encrypted filenames.

## 5. Activate the existing service

Only after every check passes, edit the actual ENV again and change **only** `JOBMITRA_GMAIL_ENABLED=false` to `JOBMITRA_GMAIL_ENABLED=true`:

```powershell
notepad.exe $envFile
Start-Service $serviceName
(Get-Service $serviceName).WaitForStatus('Running',[TimeSpan]::FromSeconds(30))
Invoke-RestMethod 'http://192.168.1.51:8000/health/ready'
Invoke-RestMethod 'http://192.168.1.51:8000/api/ats-v2/health'
Invoke-RestMethod 'http://192.168.1.51:8000/api/v12/gmail/status'
```

Expected Gmail status: `Gmail Connected`, `enabled=true`, `sender=hr@jobmitra.com`, `mode=live`, `deployment=windows_office`. Status may refresh an expired token but never sends email. If any check fails, keep Gmail disabled; do not send another test or bypass LocalSystem/DPAPI checks.

Live sending remains restricted to verified direct Office LAN access under Jobmitra's existing shared-access policy. It does not establish an individual authenticated employee identity. Existing recruiter confirmation, canonical recipient review, attachments, durable history and duplicate/unknown-outcome safeguards remain unchanged.

No Candidate/Company Payment email composer is added. Company Proposal remains copy-only. This runbook does not change application logic, schemas, NSSM settings or authorization policy. Native Windows enrollment and activation must be performed and verified on the target service.
