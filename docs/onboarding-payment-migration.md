# Onboarding/payment extension v1 — prepared, not applied to the office database

The existing confirmed `jd_candidates` membership is the placement identity. This
extension does not create another placement master or change old rows. Selection,
joining, Not Joined reasons, onboarding activities and MoU versions reuse the current
immutable recruitment event history. Existing manual billing milestones remain
historical notes, not fabricated financial receipts.

New tables:

| Table | Purpose |
| --- | --- |
| `onboarding_versions` | Immutable, LF/CRLF-portable definition manifest |
| `payment_obligations` | One candidate or company account per confirmed placement |
| `payment_terms` | Append-only confirmed amount/deadline/terms revisions |
| `payment_transactions` | Individual receipts and linked, reasoned reversals |
| `onboarding_offer_documents` | Private, immutable uploaded Offer Letter PDF versions |
| `onboarding_document_actions` | Append-only removal from the active draft; no file deletion |

`v_payment_balances` derives received/outstanding amounts from authoritative receipts
and reversals and the latest terms. Money is integer paise, never floating point.
Candidate and company accounts remain separate. No obligation, amount, due date or
historical receipt is invented by installation. Existing joined memberships are
available for subsequent employee-confirmed setup.

Foreign keys preserve membership/document/receipt ownership. Uniqueness prevents
duplicate payer accounts, terms revisions, request keys, transaction references and
reversals. Database triggers serialize on each obligation and reject overpayments,
stale terms, invalid reversals/dates and payment setup for unconfirmed placements.
All new histories reject updates, deletes and (PostgreSQL) truncation.

Amounts, terms and due dates require employee confirmation. The prototype's
automatic candidate due date is a demo rule and is not adopted. Due-soon means
within seven calendar days, as shown in the reference. Company invoice eligibility
is actual joining +30 calendar days, independent of contractual payment deadlines.
Invoice generation, tax calculations, automatic reminders and schedulers remain off.

## Framework and transaction boundary

This follows the existing explicit `workspace_store.apply_postgres` extension pattern.
It does not change public Alembic history or the sealed V12 base definition hashes.
`onboarding_store.apply_postgres` requires a caller-owned transaction and never commits.
`scripts/migrate_onboarding_payments.py` is read-only by default. Its explicit apply
path owns one transaction containing DDL, manifest, complete original-row/ID/field
fingerprint reconciliation and constraint/trigger validation. Any precommit failure
rolls the whole transaction back. Repeat application validates the same manifest
without recreating tables or changing rows. Startup never installs this extension.

The extension is optional in startup validation: both the current pre-extension store
and a fully migrated store are accepted. Partial or mismatched extensions fail closed.
Runtime queries remain explicitly isolated to the configured V12 namespace.

## Verified Mac rehearsal — 4 December 2026

Office connection was verified through `psql` and the app adapter:
`192.168.1.51:5432 / jobmitra_dev / jobmitra_v12_dev_20261123_integration`,
PostgreSQL 18.6. Read-only counts: 358 candidates, 150 companies, 19 JDs,
152 memberships, 1,713 recruitment events, 36 resumes, 9 company proposals and
6 confirmed placements. These are observations, not fixed migration expectations.

After explicit approval for a private Mac export, a complete custom archive was
created and fully read through `pg_restore`, then restored with `--no-owner --no-acl`
only into a new local database on a private Unix-socket-only PostgreSQL cluster.
Backup location and detailed reconciliation stay in ignored/private local reports;
no row data, backup or private configuration is committed.

Rehearsal results:

- Complete archive read and restore passed.
- Intentional rollback removed all uncommitted extension objects; original rows
  remained identical.
- Migration preserved counts, primary-key fingerprints and every original column
  fingerprint across **100 pre-existing tables**, including public and sealed schemas.
- Repeat execution and full application schema validation passed.
- Synthetic PostgreSQL/SQLite checks exercise partial/full balances, independent
  payer accounts, immutable history, reversal auditing, duplicate/concurrent
  overpayment protection and portable manifests.

The office database has received **no migration or data writes**. Further application
checkpoints and browser verification are reported separately as they are completed.

## Production procedure — requires separate approval

Do not execute the apply command until the complete application release is reviewed
and a maintenance window is approved. Verify the actual NSSM environment/target.
Pause every writer, including Mac instances, before taking a fresh complete backup.
Use a protected private backup folder and the existing authorized DB account.
Do not copy a Mac credential path or private ENV into Windows Git tracking.

Example Administrator PowerShell, **only during approved maintenance**:

```powershell
Set-Location C:\Users\PC\Documents\jobmitra-saas\jobmitra-sop-saas
Stop-Service JobmitraV12
# Confirm all other database writers are paused before proceeding.
$backup = 'D:\JobmitraData\backups\onboarding-' + (Get-Date -Format yyyyMMdd-HHmmss) + '.dump'
$env:JOBMITRA_MIGRATION_BACKUP = $backup
# The backup parent must already have reviewed private ownership/ACLs.
uv run --env-file .env --no-sync python -c "import os,subprocess; from jobmitra.core.config import Settings; s=Settings(); e=dict(os.environ,PGHOST=s.db_host,PGPORT=str(s.db_port),PGDATABASE=s.db_name,PGUSER=s.db_user,PGPASSWORD=s.db_password.get_secret_value(),PGSSLMODE=s.db_sslmode); subprocess.run(['pg_dump','-Fc','--lock-wait-timeout=15s','--file',os.environ['JOBMITRA_MIGRATION_BACKUP']],env=e,check=True)"
if ($LASTEXITCODE -ne 0) { throw 'Backup failed; do not migrate' }
$sha = (Get-FileHash -Algorithm SHA256 -LiteralPath $backup).Hash.ToLowerInvariant()
uv run --no-sync python scripts/migrate_onboarding_payments.py --env-file .env --expected-host 192.168.1.51 --expected-database jobmitra_dev --expected-schema jobmitra_v12_dev_20261123_integration
if ($LASTEXITCODE -ne 0) { throw 'Read-only preflight failed' }
# APPROVAL GATE: only after the migration/release is separately approved.
uv run --no-sync python scripts/migrate_onboarding_payments.py --env-file .env --expected-host 192.168.1.51 --expected-database jobmitra_dev --expected-schema jobmitra_v12_dev_20261123_integration --apply --approved-maintenance --backup $backup --backup-sha256 $sha
if ($LASTEXITCODE -ne 0) { throw 'Migration stopped; inspect result before any restart' }
Start-Service JobmitraV12
Invoke-RestMethod http://127.0.0.1:8000/health/ready
Invoke-RestMethod http://127.0.0.1:8000/api/ats-v2/health
```

`pg_dump`/`pg_restore` 18 must be available on PATH; `--pg-bin` can specify their
directory for archive validation. Dependencies otherwise remain unchanged. The dump
must be nonempty, less than 24 hours old, checksum-matched and fully readable. The
backup command passes secrets in the child process environment, never command text
or output. Confirm its complete restore independently before final production approval.

Before commit, transaction rollback is the recovery path. After commit, preserve
the extension and all newly recorded history. Roll back application presentation to
an extension-aware checkpoint rather than dropping tables. Do not automatically
downgrade, truncate or restore over the active database. Stop and review any
post-commit validation failure before restarting writers.
