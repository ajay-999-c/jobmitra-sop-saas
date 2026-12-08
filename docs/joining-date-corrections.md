# Audited joining-date corrections

> Historical v1 report. The unrestricted calendar-date policy and current
> migration/deployment instructions are in [Joining Date calendar policy](joining-date-calendar-policy.md).
> The older date bounds and v1-only installation notes below are superseded.

## Investigation and office verification

Read-only verification on 7 December 2026 used the original PostgreSQL server
`192.168.1.51:5432`, database `jobmitra_dev`, schema
`jobmitra_v12_dev_20261123_integration`. PostgreSQL reports version 18.6.
The configured application adapter validated the existing base, JD workspace and
onboarding/payment manifests. No replacement database was used to investigate
actual office records.

| Existing office records | Count |
| --- | ---: |
| Candidates | 395 |
| Companies | 151 |
| JDs | 22 |
| Candidate/JD memberships | 189 |
| Confirmed Joined placements | 9 |
| Candidate and company payment accounts, combined | 18 |
| Confirmed terms revisions | 4 |
| Financial transactions | 2 |

Every actual Joined placement passed the new read-only date/finance context
query. The office schema does **not** yet have this new correction extension.
Saving a correction fails closed until its separately approved migration is run.
No office dates, records, prior manifests or schemas were changed during this work.

The confirmed root cause is the existing `guard_record()` function: it explicitly
rejects changes to an already-confirmed joining date. Adding only a frontend Edit
button would therefore fail or require bypassing a database protection.

## Implementation

- Edit appears beside the canonical date in the candidate profile/JD History,
  Placement & Billing, onboarding history and both payment ledgers.
- The existing native date picker and onboarding dialog styling are reused.
  The saved date is prepopulated; Cancel performs no mutation.
- `GET /api/v12/approved/jobs/{job}/candidates/{candidate}/joining-date` returns
  the current date, selection/date bounds, financial fingerprint and readiness.
  Optional `?proposed=YYYY-MM-DD` previews financial conflicts read-only.
- `PATCH` on that path requires the existing access policy, same-origin checks,
  matching UUID Idempotency-Key, original date, current financial fingerprint,
  proposed date, declared actor name, correction reason and explicit confirmation.
- An acknowledged financial conflict is required when an agreed due date or
  historical receipt predates the proposed date. Dates cannot precede selection,
  be in the future or follow recorded reactivation. Reactivated placements retain
  the existing supervisor/explicit office policy requirement.
- The canonical `jd_candidates.joined_on` field changes in one serialized
  transaction. Membership and existing obligation parents are locked; stale dates
  or financial changes return 409. Exact retries reuse their audit receipt.
- The same transaction appends one `JOINING_DATE_CORRECTED` recruitment event with
  previous/new dates, UTC timestamp, reason, declared name, access policy and
  acknowledged conflicts. Office LAN does not authenticate an individual: names
  are explicitly `SELF_DECLARED_UNVERIFIED`, never inferred from recruiter assignment.
- All other membership facts remain unchanged, including stage, original joining
  timestamp/evidence, selection and reactivation. No second `JOINING_CONFIRMED`
  event, payment account, onboarding action, email or financial transaction is created.
- Existing views/profile/history/email context read the canonical field. Reopening
  a contextual email includes the current date in its draft key. An already-open
  pristine draft refreshes; edited drafts retain edits and block copy/send until
  explicit reload/review. Gmail's existing draft-context fingerprint now includes
  the canonical joining date, rejecting stale authorization even in another tab.
  Refreshing that context preserves the editable recipient list. OAuth, transport,
  templates, duplicate-send and uncertain-outcome safeguards are unchanged.

## Financial rules

Current `payment_terms.due_on` values are explicitly employee-confirmed terms,
not automatically derived deadlines. Corrections preserve all terms revisions,
amounts, receipts, balances and account IDs. Ledgers flag agreed deadlines or
historical payments that predate the corrected joining date. Financial records
are not silently rewritten to remove a warning.

Existing company invoice eligibility is recomputed as joining +30 days; the
existing Placement & Billing follow-up is joining +15 days. These are derived
values, not new invoices or payment obligations. Invoice generation remains on hold.

## New explicit migration

`scripts/migrate_joining_dates.py` installs only:

1. `joining_date_versions`, a protected version/checksum metadata table.
2. Its update/delete and truncate guards.
3. The reviewed replacement of `guard_record()`, preserving every original rule
   except a narrow audited date-correction exception.

No business columns, records, indexes, foreign keys or payment data are added,
removed or backfilled. The base/onboarding SQL and their stored manifests remain
unchanged. New SQL uses LF-normalized hashing and an LF Git attribute.

The migration refuses an unfamiliar original guard. It allows a correction only
when a matching immutable event exists in the **same PostgreSQL transaction**,
with matching membership, old/new date, request fingerprint/key and actor, while
all other business fields remain identical. Historical confirmation timestamps
and evidence remain immutable. Startup verifies the new manifest, actual guard
body, search path, invoker security and trigger inventory when installed.

The runner owns the sole transaction; the installer never commits. Before COMMIT,
it compares row counts, primary-key fingerprints and every original field across
all existing database tables, verifies the installed guard twice, checks trigger
inventory and validated constraints. It supports a deliberate rollback probe and
repeat application without duplicate metadata. Startup never runs migrations.

## Rehearsal and focused checks

A fresh complete office archive was read-verified by `pg_restore`, SHA-256 checked
and restored only into the private Unix-socket PostgreSQL 18 instance on Mac.
Its path/checksum and before/after details are kept in a private runtime report,
not Git. Rehearsal rollback, apply and repeat preserved all **106** original tables'
counts, IDs and field fingerprints; full application schema validation passed.
This rehearsal archive is temporary evidence, **not** a substitute for a fresh
persistent deployment backup after stopping office writers.

Focused coverage includes PostgreSQL canonical correction/read-back, idempotency,
concurrency, stale finance/date checks, rollback, unauthorized/cross-origin requests,
Office LAN authorization and spoofed-proxy rejection, financial conflicts, historical
confirmation protection, LF/CRLF portability, tampered manifests, stale email context
and existing mocked Gmail/recipient regression tests. Browser checks use only
controlled synthetic PostgreSQL records for mutations; office checks remain read-only.

Browser evidence covers Edit/Cancel/Save, mandatory conflict review, both ledgers,
profile and correction history, reload persistence, onboarding, email context and
mobile dialog bounds. Private screenshots stay outside Git under `output/playwright/`.
Native Windows verification remains pending; no emails were sent.

Final focused run: **120 Python tests and 62 JavaScript checks passed**. Ruff,
Python/JavaScript syntax, Git whitespace and canonical generated-source checks
also passed. Chromium console and page-error checks passed after using `pagehide`
for iframe listener cleanup. No full application suite was run.

## Deployment gate and commands

Do not execute the following until the new migration and deployment are approved.
Do **not** rerun `migrate_onboarding_payments.py` or payment reconciliation/backfill.
No new dependencies, ENV settings, storage permissions or NSSM configuration are needed.
The new application can start against the existing office schema; correction saves
remain gated until migration. After migration, retain this code revision: older
application code rejects the additional strict table inventory.

Read-only Windows preflight, using the existing service ENV:

```powershell
.\.venv\Scripts\python.exe scripts\migrate_joining_dates.py --env-file .env --expected-host 192.168.1.51 --expected-database jobmitra_dev --expected-schema jobmitra_v12_dev_20261123_integration
```

At an approved maintenance window, stop **all** office database writers, including
NSSM and Mac instances. Use a persistent restricted backup folder. The following
uses PostgreSQL's private password prompt; never put its password on a command line:

```powershell
Stop-Service JobmitraV12
$backup = 'D:\JobmitraData\backups\jobmitra-before-joining-correction-' + (Get-Date -Format 'yyyyMMdd-HHmmss') + '.dump'
pg_dump -h 192.168.1.51 -p 5432 -U jobmitra_app -d jobmitra_dev -W -Fc -f $backup
if ($LASTEXITCODE -ne 0) { throw 'Backup failed; do not migrate' }
pg_restore --list $backup | Out-Null
if ($LASTEXITCODE -ne 0) { throw 'Archive inventory failed; do not migrate' }
pg_restore --file NUL $backup
if ($LASTEXITCODE -ne 0) { throw 'Complete archive read failed; do not migrate' }
$hash = (Get-FileHash -Algorithm SHA256 -LiteralPath $backup).Hash.ToLowerInvariant()
.\.venv\Scripts\python.exe scripts\migrate_joining_dates.py --env-file .env --expected-host 192.168.1.51 --expected-database jobmitra_dev --expected-schema jobmitra_v12_dev_20261123_integration --backup $backup --backup-sha256 $hash --apply --approved-maintenance
if ($LASTEXITCODE -ne 0) { throw 'Migration/validation failed; keep writers stopped and review' }
Start-Service JobmitraV12
curl.exe --fail http://192.168.1.51:8000/health/ready
curl.exe --fail http://192.168.1.51:8000/api/ats-v2/health
```

Use full PostgreSQL binary paths or `--pg-bin` if not in PATH. Verify drive/folder
existence and private backup permissions first. The migration requires the
configured account to own the reviewed function and have schema CREATE permissions.
`--rollback-probe` is for an isolated restored rehearsal, not a shortcut around
maintenance approval. A pre-COMMIT failure rolls back; after a committed migration,
stop and review any validation failure. Never automatically downgrade, drop the
extension or restore over office records. After an approved code update and successful restart, use Ctrl+F5 on the office
application to reload the reviewed generated assets. No push/deployment was performed here.


## Changed files in this checkpoint

| Area | Files |
| --- | --- |
| Versioned guard and validation | `.gitattributes`, `src/jobmitra/modules/ats_v2/joining_date_v1.sql`, `joining_date_store.py`, `postgres.py` |
| Correction service and routes | `src/jobmitra/modules/ats_v2/joining_dates.py`, `joining_date_router.py`, `approved_router.py` |
| Ledger conflict flags | `src/jobmitra/modules/ats_v2/payments.py` |
| Explicit migration runner | `scripts/migrate_joining_dates.py` |
| Canonical frontend generators | `scripts/build_approved_v12.mjs`, `scripts/v12-lazy-workspace.mjs` |
| Generated assets | `src/jobmitra/static/ats_v2/approved.mjs`, `approved-candidate.mjs`, `approved-jd.mjs`, `src/jobmitra/templates/v12/approved.html` |
| Date UI and view synchronization | `src/jobmitra/static/ats_v2/joining-date.mjs`, `onboarding.mjs`, `payments.mjs`, `approved-api.mjs` |
| Email context synchronization | `src/jobmitra/modules/email_studio/gmail_recipients.py`, `src/jobmitra/static/ats_v2/email-studio.mjs`, `gmail-send.mjs` |
| Focused regressions | `tests/test_joining_dates.py`, `tests/joining-date.test.mjs` |
| Runbook and verification | `docs/joining-date-corrections.md` |

The preceding separate clipboard checkpoint and its individual template matrix
are documented in [email-copy-verification.md](email-copy-verification.md).
Approved reference HTML files retain their original SHA-256 checksums.
