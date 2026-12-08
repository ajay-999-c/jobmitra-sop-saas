# Joining Date calendar policy — 8 December 2026

This update targets `feature/performance-optimization`. **Office migration and
Windows deployment have not been performed.** This document supersedes the date
bounds and v1-only installation instructions in `joining-date-corrections.md`.

## Confirmed root causes and office inspection

Read-only connection to `192.168.1.51:5432`, PostgreSQL 18.6, database
`jobmitra_dev`, schema `jobmitra_v12_dev_20261123_integration`, account
`jobmitra_app` succeeded. The read transaction reported `transaction_read_only=on`.

The office schema still has **no `joining_date_versions` table**. Existing
onboarding/payment tables and the original business guard validate successfully.
The correction endpoint therefore reports `ready=false`. Code changes alone
cannot enable corrections safely against this original immutable-date guard.

Snapshot counts during inspection: 401 candidates, 151 companies, 22 JDs,
195 memberships, 2,118 recruitment events, 10 confirmed placements and 20 payment
accounts. These are read-only observations, not a freeze of the running office
application. Schema CREATE/ownership and guard ownership checks passed for the
configured account. Other writers were not stopped and no office SQL write ran.

There were additional limits in the shared date picker, confirmation JavaScript,
`unified.Action`, the initial-joining service, correction service and PostgreSQL
`guard_record()`: no future date, no date before selection, and no correction after
reactivation. Relevant column CHECK constraints do not add calendar-order limits;
the effective database restrictions are in the trigger function.

## Corrected behavior

- Joining date controls have no business `min`/`max`. Existing saved dates are
  prepopulated. Native calendar validity and Pydantic `date` validation remain.
- Past, today, future, pre-selection and repeated earlier/later corrections work
  with policy v2. Leap days are validated; impossible dates remain rejected.
- Editing an already Joined placement never changes its stage/outcome, original
  confirmation/evidence, selection or reactivation history. Initial joining still
  requires the existing explicit Confirm Joining action; merely choosing a date
  does not confirm joining or schedule a future status change. Proposed offer/MoU
  dates remain separate from actual confirmation.
- Membership/financial locking, authorization, supervisor protection on reactivated
  placements, audit reason/actor, stale-date and stale-finance checks, matching
  idempotency references and append-only evidence remain in effect.
- Each actual correction appends one `JOINING_DATE_CORRECTED` event. Same-date saves
  are no-ops; exact retries cannot create new joining events, accounts or emails.
- A successful save refreshes only the selected JD and candidate scope, invalidates
  the company summary signature, and publishes to the visible company view when
  applicable. Existing onboarding/payment/date-context events refresh their own
  reads. No full-workspace refresh was added. Dirty email drafts retain their
  existing stale-context review protection.

### Payment dates

Inspection confirmed that `payment_terms.due_on` is an explicitly employee-confirmed
calendar date, not a generated relative deadline. No offset/provenance column exists
that could safely distinguish another automatic payment schedule. Therefore these
agreed due dates, all terms revisions, amounts, account IDs, invoices and receipts
are preserved byte-for-byte, and conflicts remain visible for review.

The existing automatically derived values are invoice eligibility at joining +30
days and Placement & Billing follow-up at joining +15 days. These recompute from
the corrected canonical date. No financial transactions, payment accounts or invoices
are generated. Valid source dates at the calendar boundary remain allowed: if a
Python derived date would exceed year 9999, that derived value is unavailable and
shown as outside the supported calendar range instead of rejecting the saved date.

## Separately reviewed non-destructive migration

**Approval is required before office application.** Do not rerun onboarding/payment
migrations or payment backfills.

The existing `joining_date_v1.sql` is unchanged, including its SHA-256:
`7bee4d883afd64fa1adcfdfc196c0b946d23f7723fef9b86c7d55d06f34675f4`.

New `joining_date_v2.sql` SHA-256:
`3b6ebc5a0864b4da6e75d1faa7f755a0a2b4d301b572d23c064d120a9146ad27`.

The existing explicit `scripts/migrate_joining_dates.py` now installs v1 + v2
atomically if absent, or upgrades a strictly verified v1 installation to v2:

1. If absent, create only the reviewed `joining_date_versions` metadata table and
   its two existing immutable-history protection triggers, preserving v1's hash.
2. Expand that metadata table's `version=1` CHECK to `version IN (1,2)` and append
   the v2 checksum row. Never overwrite the v1 manifest.
3. Replace `guard_record()` with the same body except that joining dates are
   checked for calendar validity without selection/future bounds. All other
   business guards, transactional audit requirements, search path and invoker
   security remain identical. A regression assertion compares the exact bodies.

No business column, FK, index, grant, business row, payment record or prior schema
manifest is altered. The only CHECK replacement belongs to migration metadata.
New SQL has LF Git attributes and CRLF-normalized checksums. Modified SQL or an
unrecognized prior guard/manifest/metadata constraint fails closed.

The runner owns one transaction; neither the installer nor validation commits
independently. It snapshots all original business tables across the restored DB,
compares counts/IDs/original-field fingerprints before COMMIT, verifies original
manifest rows, installed checksums, guards, triggers and validated constraints,
and supports rollback rehearsal and repeat application. The existing full backup,
SHA-256 and approved-maintenance gates remain mandatory. Startup never migrates.
V1 installations still pass strict startup validation, but correction readiness
remains false until v2 is approved and installed. Existing ordinary joining dates
continue to work while migration is pending; unsupported wide dates fail with a
clear migration requirement rather than bypassing the old guard.

### Rehearsal results

Reused the SHA-verified complete protected Mac archive, restored into a private
socket-only PostgreSQL 18 instance. No office data was used as a writable target.

| Isolated rehearsal | Result |
| --- | --- |
| Original guard → v1+v2, deliberate rollback | Passed; no extension persisted, original business fingerprints unchanged |
| Original guard → v1+v2, apply and repeat | Passed; 121 original tables checked on first apply; 122 on repeat |
| Strict existing v1 → v2, rollback/apply/repeat | Passed; 122 original tables checked; v1 manifest preserved |
| Full application schema validation after each installation | Passed |

The private archive and raw rehearsal report remain outside Git. This rehearsal
backup is not a fresh maintenance-window office backup and is not approval to
apply the office migration.

## Focused verification

- 45 focused Python checks passed (44 workflow/ledger checks plus one runner target check): joining/calendar policy, invalid dates, initial
  past/today/future confirmation, repeated edits in both directions, leap day,
  year 1/year 9999, reconnect persistence, both payment registers, canonical views,
  immutable financial records, idempotency, stale/concurrent requests, rollback,
  authorization/Office LAN/same-origin protections, reactivated authorization,
  LF/CRLF/tamper detection, wrong-port rejection before connection and mocked Gmail stale-context rejection.
- 67 JavaScript checks passed: unbounded saved-date picker, selection/explicit
  joining, onboarding completion, payment display, scoped freshness/deduplication,
  email copy/context and mocked Gmail duplicate/uncertain-send protections.
- Actual Mac Chromium + private PostgreSQL browser workflow: open the existing
  profile Edit action, verify saved value/no min/max, save future `2027-03-01`,
  reopen with that value, save pre-selection leap day `2020-02-29`, reload and
  read it back. Profile, both payment APIs, onboarding and email context agree;
  placement remains `JOINED_CONFIRMED`; no full-workspace request occurred.
- Generator byte checks, Ruff, Python/Node syntax and Git whitespace checks passed.
  Existing FastAPI/httpx deprecation warning remains. No complete suite was run.

Native Windows verification remains pending. No real office date/status was
changed, no real email sent, and Gmail/OAuth/DPAPI/NTFS/NSSM settings are untouched.

## Modified files

- `.gitattributes`: LF handling for the new versioned SQL.
- `scripts/migrate_joining_dates.py`: v2 upgrade, preserved v1 metadata, fingerprints
  and explicit target-port validation.
- `src/jobmitra/modules/ats_v2/joining_date_v2.sql`, `joining_date_store.py`:
  versioned calendar guard and strict old/new manifest validation.
- Backend `joining_dates.py`, `unified.py`, `common.py`, `payments.py` in that
  module: unrestricted joining dates, preserved explicit confirmation, derived
  date handling and unchanged financial records.
- `src/jobmitra/static/ats_v2/onboarding.mjs`, `joining-date.mjs`, `payments.mjs`:
  date controls, targeted refresh and derived-date display.
- `tests/test_joining_dates.py`, `tests/joining-date.test.mjs`: focused regressions.
- This runbook and `docs/joining-date-corrections.md`: current policy and historical
  documentation cross-reference. Generated approved assets remain byte-identical
  to their canonical generator; no rebuild content change was necessary.

## Windows update and separately approved activation

Do not update a live service's source/static files in place. First fetch/review
without switching files; record its actual deployed commit and keep private ENV,
Gmail storage and documents intact. These instructions are manual gates, not an
automatic deployment or authorization to restart the service.

```powershell
Set-Location 'C:\Users\PC\Documents\jobmitra-saas\jobmitra-sop-saas'
git status -sb
git branch --show-current
git rev-parse HEAD
git fetch origin feature/performance-optimization
git log --oneline HEAD..origin/feature/performance-optimization
```

After separate maintenance/deployment approval, ensure all database writers are
paused. Preserve/inspect untracked files; do not reset, clean or stash blindly.
With the actual service stopped by the administrator, a clean checkout on the
expected branch can be updated:

```powershell
# MAINTENANCE/DEPLOYMENT APPROVAL GATE — administrator stops writers separately.
git switch feature/performance-optimization
git merge --ff-only origin/feature/performance-optimization
if ($LASTEXITCODE) { throw 'Update failed; keep the service stopped.' }
uv sync --locked
if ($LASTEXITCODE) { throw 'Locked install failed.' }
# Existing Node/npm generator dependencies; no application dependency change.
npm ci --ignore-scripts
node scripts/build_approved_v12.mjs --check
if ($LASTEXITCODE) { throw 'Generated assets mismatch.' }
```

Read-only migration preflight uses the **actual service ENV/overrides**, not a
Mac-specific ENV or a replacement DB. For the confirmed `.env` deployment:

```powershell
.\.venv\Scripts\python.exe scripts\migrate_joining_dates.py --env-file .env --expected-host 192.168.1.51 --expected-port 5432 --expected-database jobmitra_dev --expected-schema jobmitra_v12_dev_20261123_integration
if ($LASTEXITCODE) { throw 'Migration preflight failed.' }
```

**Office migration approval gate:** while every writer remains stopped, create a
fresh complete backup in an already secured persistent NTFS backup directory.
Do not change an existing folder's ACL or expose a password in the command line.
Use the server's existing SSL policy and PostgreSQL 18 client tools:

```powershell
$PgBin = 'C:\Program Files\PostgreSQL\18\bin'
$BackupDir = Read-Host 'Existing approved secure backup directory'
if (!(Test-Path -LiteralPath $BackupDir -PathType Container)) { throw 'Secure backup directory required.' }
$Backup = Join-Path $BackupDir ('before-joining-policy-v2-' + (Get-Date -Format yyyyMMddTHHmmss) + '.dump')
if (Test-Path -LiteralPath $Backup) { throw 'Refusing overwrite.' }
& "$PgBin\pg_dump.exe" --host=192.168.1.51 --port=5432 --username=jobmitra_app --dbname=jobmitra_dev --password --format=custom --file=$Backup
if ($LASTEXITCODE -or !(Test-Path -LiteralPath $Backup) -or (Get-Item -LiteralPath $Backup).Length -eq 0) { throw 'Backup failed.' }
& "$PgBin\pg_restore.exe" --list $Backup > $null
if ($LASTEXITCODE) { throw 'Unreadable backup directory.' }
& "$PgBin\pg_restore.exe" --file=NUL $Backup
if ($LASTEXITCODE) { throw 'Unreadable backup data.' }
$Hash = (Get-FileHash -LiteralPath $Backup -Algorithm SHA256).Hash.ToLowerInvariant()
Get-Item -LiteralPath $Backup | Select-Object FullName,Length
"Backup SHA-256: $Hash"
# Execute ONLY AFTER explicit office migration approval:
.\.venv\Scripts\python.exe scripts\migrate_joining_dates.py --env-file .env --expected-host 192.168.1.51 --expected-port 5432 --expected-database jobmitra_dev --expected-schema jobmitra_v12_dev_20261123_integration --backup $Backup --backup-sha256 $Hash --pg-bin $PgBin --apply --approved-maintenance
if ($LASTEXITCODE) { throw 'Migration stopped; keep writers stopped and review.' }
```

Validate the application against the original schema before an approved restart.
Only after successful committed migration/schema validation and separate service
activation approval may the administrator use:

```powershell
Start-Service JobmitraV12
(Get-Service JobmitraV12).WaitForStatus('Running',[TimeSpan]::FromSeconds(60))
Invoke-RestMethod 'http://192.168.1.51:8000/health/ready'
Invoke-RestMethod 'http://192.168.1.51:8000/api/ats-v2/health'
# Read-only check with an existing Joined candidate/JD; no office edit is needed.
$JobId = Read-Host 'Existing Joined placement JD ID'
$CandidateId = Read-Host 'Its candidate ID'
Invoke-RestMethod "http://192.168.1.51:8000/api/v12/approved/jobs/$JobId/candidates/$CandidateId/joining-date"
```

Require `ready=true`, PostgreSQL health and correct saved date. Use a fresh browser
context; verify Edit prepopulation and no min/max without saving office changes.
Use isolated synthetic records for native write tests. If pre-COMMIT validation
fails, the runner rolls back. If post-COMMIT validation fails, keep writers stopped,
report it and do not downgrade or restore an old DB over current records. Old v1-only
code cannot validate a v2 manifest; do not roll code back across that boundary
without a separately reviewed compatibility/recovery plan.
