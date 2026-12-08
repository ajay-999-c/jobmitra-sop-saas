# Phase 1 performance deployment readiness — 8 December 2026

This is a preparation runbook, **not production activation approval**. The office
service stays running. Review starts from optimization commit
`74926be695feab76542b55ca9c06788c99434c1a`; use the final reviewed remote tip for the
preview. Stable comparison code is `73cfa17993efb0fe2e1000be126e574bcf361dda`, also
`pre-react-migration-2026-12-08`. Record the actually deployed Windows commit:
it may differ from that comparison baseline.

No Windows session is available from this Mac. Native checks and Windows backups
below remain unexecuted gates. Mac measurements and recovery files are not
Windows performance, NTFS, DPAPI or document-recovery evidence. Never run database
migrations, payment reconciliation, or the pending Joining Date migration here.

## 1. Read-only Windows inventory (Administrator PowerShell 5.1)

Do not print `.env`, registry environment blocks, connection URLs, tokens or full
process command lines. Do not use PowerShell transcription for private steps.

```powershell
$ErrorActionPreference = 'Stop'
$Service = Get-CimInstance Win32_Service -Filter "Name='JobmitraV12'"
$Service | Select-Object Name,State,StartName,ProcessId
$Params = Get-ItemProperty 'HKLM:\SYSTEM\CurrentControlSet\Services\JobmitraV12\Parameters'
$Params | Select-Object Application,AppDirectory,AppStdout,AppStderr
$Project = [string]$Params.AppDirectory
if (!(Test-Path -LiteralPath (Join-Path $Project 'src\jobmitra\main.py'))) { throw 'Verify actual service project directory.' }
Set-Location -LiteralPath $Project
$Deployed = (git rev-parse HEAD).Trim()
if ($LASTEXITCODE) { throw 'Cannot identify deployed revision.' }
"Deployed commit: $Deployed"
git branch --show-current
git status --short
# Review every change; do not stash, reset, clean or overwrite a dirty checkout.
$Python = Join-Path $Project '.venv\Scripts\python.exe'
& $Python --version
& $Python -c 'import fastapi,sqlalchemy,psycopg,pydantic_settings,reportlab,pypdf,google.auth,googleapiclient.discovery,google_auth_httplib2; print("Required imports: PASS")'
if ($LASTEXITCODE) { throw 'Dependency/environment check failed.' }
uv lock --check
if ($LASTEXITCODE) { throw 'Lockfile check failed.' }

# Identify only the service-selected ENV path, without printing its contents.
$Match = [regex]::Match([string]$Params.AppParameters, '--env-file\s+(?:"([^"]+)"|([^\s]+))')
$EnvFile = if ($Match.Success) { if ($Match.Groups[1].Success) { $Match.Groups[1].Value } else { $Match.Groups[2].Value } } else { Join-Path $Project '.env' }
if (![IO.Path]::IsPathRooted($EnvFile)) { $EnvFile = Join-Path $Project $EnvFile }
"Service ENV path: $EnvFile"
if (!(Test-Path -LiteralPath $EnvFile)) { throw 'Service ENV file missing.' }
$Names = 'JOBMITRA_V12_BACKEND|JOBMITRA_DB_HOST|JOBMITRA_DB_PORT|JOBMITRA_DB_NAME|JOBMITRA_DB_USER|JOBMITRA_V12_POSTGRES_SCHEMA|JOBMITRA_ATS_V2_RESUME_STORAGE_ROOT|JOBMITRA_UNIFIED_V12_PROPOSAL_STORAGE_ROOT|JOBMITRA_DOCUMENT_STORAGE_ROOT|JOBMITRA_GMAIL_CREDENTIALS_FILE|JOBMITRA_GMAIL_TOKEN_FILE|JOBMITRA_GMAIL_DEPLOYMENT|JOBMITRA_HTTP_TEXT_COMPRESSION_ENABLED'
Get-Content -LiteralPath $EnvFile | ForEach-Object { if ($_ -match "^\s*($Names)\s*=\s*([^#\r\n]*)$") { "$($Matches[1])=$($Matches[2])" } }
foreach ($Entry in @($Params.AppEnvironment) + @($Params.AppEnvironmentExtra)) {
  if ($Entry -match "^($Names)=([^\r\n\x00]*)$") { "NSSM override: $($Matches[1])=$($Matches[2])" }
}
Invoke-RestMethod 'http://192.168.1.51:8000/health/ready' | ConvertTo-Json -Depth 3
Invoke-RestMethod 'http://192.168.1.51:8000/api/ats-v2/health' | ConvertTo-Json -Depth 3
```

Expected target, **confirm rather than assume**: PostgreSQL
`192.168.1.51:5432/jobmitra_dev`, schema
`jobmitra_v12_dev_20261123_integration`, account `jobmitra_app`, LocalSystem service.
Confirm the actual service Python/uv executable and arguments privately. If
`AppEnvironment` replaces the normal inherited environment, reproduce that behavior;
never treat an interactive administrator's environment as the service environment.

Do not call Gmail status merely for inventory: it may refresh and persist a token.
Use the no-refresh check in section 3. Do not reinstall dependencies in the live
virtual environment during this read-only phase.

## 2. Native backup gate

Use a separately secured, persistent NTFS destination already approved for backups,
for example `D:\JobmitraBackups\phase1-<timestamp>`. **Do not use an ordinary
user-writable folder or a temporary directory.** Before writing secrets there,
verify SYSTEM ownership, protected DACL, only SYSTEM/Administrators allowed, no
reparse points and enough space. If the destination is not already protected,
stop and request its separate provisioning approval; do not repair live ACLs here.

Back up these Windows-specific assets using the existing approved backup product:

- Complete PostgreSQL custom archive, full restore verification and SHA-256.
- Actual service-selected private ENV, effective NSSM registry settings and deployed
  commit/package versions. Registry exports may contain credentials: private backup only.
- All configured resume/original/altered/parsed, proposal/MoU/offer and legacy document
  roots, preserving bytes, relative paths, owner, protected ACLs and timestamps.
- Gmail encrypted client/token envelopes and existing lock files, with their ACLs.
  Do not provision, regenerate, decrypt into a backup report or delete any token.
- A verified Windows recovery image/system-state strategy covering the LocalSystem
  profile/DPAPI keys on this machine. Copying `.dpapi.json` alone does **not** prove
  decryption after machine replacement. Test same-machine and approved disaster
  recovery separately, without publishing DPAPI keys or plaintext credentials.

The running service can change documents, tokens and DB records while files are
copied. Use the organization's consistent snapshot/backup facility for a preview
snapshot. A sequential copy is not a consistent final cutover backup. Require a
fresh quiesced final backup only after separately approved maintenance. Do not stop
JobmitraV12 now to obtain it.

For a complete PostgreSQL backup, use the credentials loaded privately from the
**actual service environment**. These commands prompt for a password instead of
putting one in command history; select PostgreSQL client tools matching the server
major version (18 for the verified Mac archive; check the live server first).
The destination below must already pass the private-directory gate.

```powershell
$PgBin = 'C:\Program Files\PostgreSQL\18\bin'
$BackupRoot = Read-Host 'Existing approved private NTFS backup directory'
if (!(Test-Path -LiteralPath $BackupRoot -PathType Container)) { throw 'Backup directory missing.' }
$Dump = Join-Path $BackupRoot ('jobmitra_dev-' + (Get-Date -Format 'yyyyMMddTHHmmss') + '.dump')
if (Test-Path -LiteralPath $Dump) { throw 'Refusing backup overwrite.' }
& "$PgBin\pg_dump.exe" --host=192.168.1.51 --port=5432 --username=jobmitra_app --dbname=jobmitra_dev --password --format=custom --file=$Dump
if ($LASTEXITCODE -ne 0 -or !(Test-Path -LiteralPath $Dump) -or (Get-Item -LiteralPath $Dump).Length -eq 0) { throw 'Backup failed; do not continue.' }
& "$PgBin\pg_restore.exe" --list $Dump > $null
if ($LASTEXITCODE) { throw 'Archive directory unreadable.' }
& "$PgBin\pg_restore.exe" --file=NUL $Dump
if ($LASTEXITCODE) { throw 'Archive data stream unreadable.' }
Get-Item -LiteralPath $Dump | Select-Object FullName,Length,LastWriteTimeUtc
Get-FileHash -LiteralPath $Dump -Algorithm SHA256
```

Use the actual SSL policy/CA configuration through existing private libpq settings;
never weaken TLS to make a backup work. Include global roles separately through an
administrator-approved cluster backup if the application account cannot read them.
An archive `--list` alone does not prove restore success: complete the restore below.
Keep backup manifests, SHA values and restore logs private if they identify clients.

## 3. LocalSystem-only read-only credential/storage check

Review the actual roots from section 1. Expected historical roots are
`D:\JobmitraData\resumes`, `D:\JobmitraData\proposals`, and configured legacy documents;
parsed versions share resume storage. Inspect roots and existing encrypted files:

```powershell
$Paths = @('D:\JobmitraData\resumes','D:\JobmitraData\proposals',
 'D:\JobmitraData\secrets\gmail',
 'D:\JobmitraData\secrets\gmail\gmail_credentials.dpapi.json',
 'D:\JobmitraData\secrets\gmail\gmail_token.dpapi.json')
foreach ($Path in $Paths) {
  $Item = Get-Item -LiteralPath $Path -Force
  $Acl = Get-Acl -LiteralPath $Path
  [pscustomobject]@{Path=$Path;Attributes=$Item.Attributes;Owner=$Acl.GetOwner([System.Security.Principal.SecurityIdentifier]).Value;Protected=$Acl.AreAccessRulesProtected}
  $Acl.Access | Select-Object IdentityReference,FileSystemRights,AccessControlType,IsInherited
}
Get-Volume -DriveLetter D | Select-Object DriveLetter,FileSystem
```

Do not run permission repair, enrollment, provisioning or `--refresh-check` on live
files. Under an existing approved LocalSystem console (Sysinternals PsExec, if
already available; do not install anything as part of this phase):

```powershell
# Administrator console; this opens a new console, not a second Jobmitra service.
& 'C:\Tools\PsExec64.exe' -accepteula -s -i powershell.exe -NoProfile
# In the SYSTEM console, confirm SID S-1-5-18:
whoami /user
Set-Location 'C:\Users\PC\Documents\jobmitra-saas\jobmitra-sop-saas'
# Reproduce private NSSM environment overrides and its exact ENV file privately.
# For the verified standard .env service configuration:
$env:PYTHONPATH = 'src'
& '.\.venv\Scripts\python.exe' scripts\protect_windows_gmail.py
```

If the service uses another ENV file, use its existing `uv run --no-sync --env-file
<actual-private-file>` invocation and the same overrides, rather than copying secrets
into commands or assuming `.env`. If PsExec is unavailable, have the Windows
administrator use an approved one-shot SYSTEM task; no NSSM configuration change
is required. Verify the helper's JSON says PASS, LocalSystem, DPAPI CurrentUser,
private NTFS PASS, `token_refresh_checked=false`, `email_attempted=false`.
A token lock may transiently be busy while the service works; wait and retry the
read-only diagnostic, never delete the lock. Read-only success does not certify
refresh/write persistence: test those with a private copy and mocked transport
in the native preview, not with live Gmail.

## 4. Separate Windows checkout and restored database

Use a new empty private preview path; **never switch the running service tree**.
The following modifies only the new preview clone. Review remote tip and pin it.

```powershell
$Preview = 'D:\JobmitraPreview\phase1'
if (Test-Path -LiteralPath $Preview) { throw 'Choose a new empty preview path.' }
git clone --branch feature/performance-optimization --single-branch https://github.com/ajay-999-c/jobmitra-sop-saas.git $Preview
if ($LASTEXITCODE) { throw 'Preview clone failed.' }
Set-Location -LiteralPath $Preview
$Target = (git rev-parse HEAD).Trim()
git ls-remote origin refs/heads/feature/performance-optimization
"Preview target: $Target"
git status --short
uv sync --locked
if ($LASTEXITCODE) { throw 'Preview locked install failed.' }
& '.\.venv\Scripts\python.exe' -c 'import fastapi,psycopg,reportlab,pypdf,google.auth,googleapiclient.discovery; print("Imports PASS")'
npm ci --ignore-scripts
if ($LASTEXITCODE) { throw 'Locked frontend-tool installation failed.' }
node scripts/build_approved_v12.mjs --check
if ($LASTEXITCODE) { throw 'Backend/generated-asset revision mismatch.' }
```

Have the database administrator provide a **new empty isolated PostgreSQL database**
(e.g. `jobmitra_phase1_preview_20261208`) and a role restricted to it. The existing
application role previously lacked CREATEDB. Do not grant it production-superuser
rights, restore into `jobmitra_dev`, or create this preview inside active office
schemas. Confirm destination identity before restoring. In an approved private
preview server/database:

```powershell
$PreviewHost = Read-Host 'Approved isolated PostgreSQL server address'
$PreviewDb = 'jobmitra_phase1_preview_20261208'
$PreviewUser = Read-Host 'Isolated restore role'
if ($PreviewDb -eq 'jobmitra_dev') { throw 'Refusing active office target.' }
& "$PgBin\psql.exe" --host=$PreviewHost --username=$PreviewUser --dbname=$PreviewDb --password --no-psqlrc --command='SELECT current_database(),inet_server_addr(),current_user,version();'
if ($LASTEXITCODE) { throw 'Preview identity check failed.' }
& "$PgBin\pg_restore.exe" --host=$PreviewHost --username=$PreviewUser --dbname=$PreviewDb --password --exit-on-error --no-owner --no-privileges $Dump
if ($LASTEXITCODE) { throw 'Restore failed; no preview or deployment approval.' }
```

A private database name alone is insufficient: confirm it is empty and the role
cannot write office databases. Reconcile every restored table's row counts, IDs
and original-field fingerprints with a read-only source snapshot, accounting for
ongoing office writes since backup. Never compare a moving office database to an
older archive and report those legitimate changes as loss.

Prepare **private** preview settings using the existing service ENV as a reference,
with these explicit overrides, in a new file excluded by Git:

```dotenv
JOBMITRA_V12_BACKEND=postgresql
JOBMITRA_DB_HOST=<approved-preview-host>
JOBMITRA_DB_NAME=jobmitra_phase1_preview_20261208
JOBMITRA_DB_USER=<isolated-preview-role>
JOBMITRA_DB_PASSWORD=<private-preview-password>
JOBMITRA_V12_POSTGRES_SCHEMA=jobmitra_v12_dev_20261123_integration
JOBMITRA_V12_POSTGRES_DEVELOPMENT=true
JOBMITRA_ATS_V2_ENABLED=true
JOBMITRA_UNIFIED_V12_ENABLED=true
JOBMITRA_UNIFIED_V12_LOCAL_DIRECT_EDITING=true
JOBMITRA_OFFICE_LAN_ENABLED=false
JOBMITRA_REMOTE_ACCESS_ENABLED=false
JOBMITRA_GMAIL_ENABLED=false
JOBMITRA_HTTP_TEXT_COMPRESSION_ENABLED=false
JOBMITRA_ATS_V2_RESUME_STORAGE_ROOT=D:/JobmitraPreview/phase1/runtime/resumes
JOBMITRA_UNIFIED_V12_PROPOSAL_STORAGE_ROOT=D:/JobmitraPreview/phase1/runtime/proposals
JOBMITRA_DOCUMENT_STORAGE_ROOT=D:/JobmitraPreview/phase1/runtime/documents
```

Keep the existing validated TLS settings, timezone, proposals feature flag and
required non-secret settings. Do not point preview storage at production roots.
All direct-editing storage must be beneath that preview checkout's `runtime/`.
Provision these **new** private NTFS directories under SYSTEM using the established
storage policy; do not change existing office ACLs. Run under LocalSystem to test
native storage, with a verified private ENV and no inherited office overrides:

```powershell
Set-Location 'D:\JobmitraPreview\phase1'
uv run --no-sync --env-file .env.phase1.preview python -m uvicorn jobmitra.main:app --app-dir src --host 127.0.0.1 --port 8920 --workers 1 --no-access-log --no-proxy-headers
# In a second local console:
Invoke-RestMethod 'http://127.0.0.1:8920/health/ready'
Invoke-RestMethod 'http://127.0.0.1:8920/api/ats-v2/health'
```

Only loopback is bound; no firewall change, second office service, public tunnel,
NSSM change or office scheduler is authorized. `uv --env-file` does not override
inherited variables: the Windows reviewer must verify the effective Settings
inside the preview process before any write test. Stop on an office DB/root,
compression enabled, or Gmail enabled. Use the canonical `validate_postgres`
read-only validator; do not invoke a migration to make readiness pass. A pending
schema error is a blocker, not permission to migrate.

## 5. Native acceptance matrix and Windows Codex handoff

Give the Windows Codex session this instruction:

> Read AGENTS.md, this runbook and docs/phase1-performance-2026-12-08.md. Inspect
> actual JobmitraV12 configuration read-only; do not stop/reconfigure the office
> service. Verify protected backups, restore only to the administrator-approved
> isolated PostgreSQL database, and pin the reviewed remote optimization tip in
> a separate checkout. Keep compression and Gmail disabled. Test native storage
> as LocalSystem, using synthetic records only. Never use the POSIX-only socket
> fixture against the office database or weaken its guards. Reuse its parity and
> all-existing-row preservation assertions with explicit native preview connection
> settings. Use mocked Gmail transport; do not send messages. Stop on any target,
> backup, native ACL/DPAPI, schema or data-preservation failure. Keep reports private.
> Do not deploy, migrate, backfill, change office ENV/NSSM/ACLs or push changes.

Compare the deployed baseline and candidate in **separate pinned checkouts**,
locked venvs, fresh browser contexts and the same restored snapshot, host, CPU,
viewport and network. Do not benchmark an office live baseline against a local
preview and attribute the difference to code. Measure compression **off** first.
Use the prior report's definitions: navigation start to usable populated DOM,
request start/TTFB/complete, decoded/transmitted bytes, request/SQL counts,
console/API errors, CPU and memory. Report at least 20 cold/fresh-context and
20 warm samples per comparable workflow, median/p95, machine/browser versions,
cache conditions, dataset size and whether browser is local or office LAN.

| Native workflow | Required check |
| --- | --- |
| Cold/warm dashboard | ≤1.5s cold; ≤500ms warm; global counts agree with SQL |
| First Candidate/Company navigation | Each ≤1s; cached navigation ≤200ms; no full `/api/v12/approved/state` request |
| Candidate search | Filters/pagination/search/parity, no duplicate identical reads |
| JD pipeline/profile | Stage/count/history/eligibility parity, Overview/Back context |
| Parsed JSON | Save draft, visible review/version history, explicit approval/read-back |
| Company details | Edit/read-back, contacts/placement analytics, no lost dirty input |
| Email | Context, recipients, Face-to-Face variables, guidelines, Copy Formatted and Copy Subject; paste unsent draft only |
| Onboarding/offer/resumes | Saved indicators, synthetic upload/replace/download, exact bytes/hash |
| Candidate + company payments | Balances/history/count parity, idempotent synthetic actions; no office backfill |
| Two employee browser contexts | Changes converge; stale requests cannot revert newer data; dirty forms preserved |
| Gmail under actual identity | Read-only live vault check; refresh/persist/ambiguous-send tests mocked with private encrypted copy |

Check all historical recruitment/payment rows, not just visible page totals.
Register a synthetic candidate and company, create/attach a synthetic JD, exercise
resumes/offer/onboarding and validate duplicate races only in the restored DB;
verify every pre-existing row fingerprint remains present afterward. Do not
silently edit imported actual recruitment records even inside screenshots.

Existing focused JS commands (no full suite):

```powershell
node --test tests/scoped-reads.test.mjs tests/jd-sync.test.mjs
node scripts/build_approved_v12.mjs --check
git diff --check
```

POSIX restored-PostgreSQL fixtures explicitly require a private Mac Unix socket;
they cannot be claimed as native Windows tests. Run native equivalents before
production approval. Review optional compression independently for CPU, latency,
ETag/304, Vary, no-store, binary exclusions and side channels; leave production
`JOBMITRA_HTTP_TEXT_COMPRESSION_ENABLED=false` until separately approved.

## 6. Activation and rollback — only after explicit approval

Before executing: native matrix passes, final target hash reviewed, Windows
backup/recovery proven, clean deployed tree, existing service settings recorded,
private ENV unchanged, and a maintenance window/writer pause separately approved.
Do not execute these commands as part of deployment preparation.

```powershell
# APPROVAL GATE: then use the recorded actual project and deployed commit.
Set-Location -LiteralPath $Project
if (git status --porcelain --untracked-files=no) { throw 'Tracked changes block deployment.' }
# Also review untracked files; preserve historical/private material.
$RollbackCommit = $Deployed
Stop-Service JobmitraV12
(Get-Service JobmitraV12).WaitForStatus('Stopped',[TimeSpan]::FromSeconds(60))
# Obtain the separately approved final consistent Windows/DB backup now; validate it.
# No migration, backfill, ENV edit or NSSM configuration change.
git fetch origin feature/performance-optimization
git switch --detach $Target
if ($LASTEXITCODE) { throw 'Checkout failed; keep service stopped.' }
uv sync --locked
if ($LASTEXITCODE) { throw 'Dependency installation failed; keep service stopped.' }
npm ci --ignore-scripts
if ($LASTEXITCODE) { throw 'Locked frontend-tool installation failed.' }
node scripts/build_approved_v12.mjs --check
if ($LASTEXITCODE) { throw 'Generated assets mismatch; keep service stopped.' }
# Revalidate exact original DB/schema/storage and compression=false before restart.
Start-Service JobmitraV12
(Get-Service JobmitraV12).WaitForStatus('Running',[TimeSpan]::FromSeconds(60))
Invoke-RestMethod 'http://192.168.1.51:8000/health/ready'
Invoke-RestMethod 'http://192.168.1.51:8000/api/ats-v2/health'
```

Reload a fresh browser context and verify network asset fingerprints plus read-only
native workflow smoke checks. A running service alone is not successful readiness.
After approved activation, if code/static verification fails, stop this service,
report the exact issue and use the recorded code checkpoint:

```powershell
# APPROVED CODE/ASSET ROLLBACK ONLY; do not reset/clean or touch office records.
Stop-Service JobmitraV12
(Get-Service JobmitraV12).WaitForStatus('Stopped',[TimeSpan]::FromSeconds(60))
Set-Location -LiteralPath $Project
if (git status --porcelain --untracked-files=no) { throw 'Dirty tree: manual review required.' }
git switch --detach $RollbackCommit
if ($LASTEXITCODE) { throw 'Rollback checkout failed.' }
uv sync --locked
if ($LASTEXITCODE) { throw 'Rollback dependencies failed.' }
Start-Service JobmitraV12
Invoke-RestMethod 'http://192.168.1.51:8000/health/ready'
Invoke-RestMethod 'http://192.168.1.51:8000/api/ats-v2/health'
```

Backend and generated assets roll back together. Preserve private ENV, OAuth files,
documents and new business records. Never restore an old DB over the active office
DB or run a downgrade for this read-performance change. The protected production
branch and pre-React tag must remain untouched throughout.
