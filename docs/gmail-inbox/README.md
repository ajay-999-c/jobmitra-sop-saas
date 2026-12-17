# Gmail Inbox in Jobmitra V12

**[Current review workflow, two sync modes, deployment and test results](optimization.md)**

The sections below document the original integration at `13b272c`. The current workflow report supersedes its UI and synchronization instructions.

Verified locally on 17 December 2026. This supersedes the Candidate Desk navigation and activation instructions in the Phase 2 report. The separate `feature/gmail-inbox` worktree starts from Phase 2 commit `c301f00c76162f49cad665b53103a43a2c185a98`. The standalone importer at `4eae77d` and its working changes were preserved.

[Inbox](inbox.png) · [Three-panel review](review.png) · [Identity comparison](duplicate.png) · [Openings](jobs.png) · [Sync history](history.png). Screenshots show synthetic data only.

## Local review

Open [Gmail Inbox](http://127.0.0.1:8000/workspace-v12/gmail-inbox). The same Jobmitra FastAPI process serves the JD dashboard, Candidate Desk, Email Studio, companies and employees. The inbox has its own top-level link immediately after Email. No second server, proxy or embedded application is involved. The old Candidate Intake page is removed. Previously running development previews are independent.

After a local restart, use this command on this Mac.

```sh
cd /Users/mac/Documents/jobmitra/sop-pipeline-gmail
./scripts/preview_gmail_inbox.sh
```

The launcher checks port ownership, reuses the private PostgreSQL 18 cluster in the adjacent Gmail project's ignored runtime directory and validates the local database before starting. It uses the original ATS Python environment, the new worktree's source and isolated resume storage. It requires the already prepared local review database. It binds to loopback and disables outgoing Gmail. The explicit preview exception is limited to local direct editing with the private test socket and named local databases. Only use this profile on a trusted single-user Mac. Stop the foreground process with Ctrl+C. The cluster is shared with the earlier local preview, so leave PostgreSQL running while that preview is in use.

**Database in use** — `inbox_review`, PostgreSQL over a user-only Unix socket on port 54833, schema `jobmitra_v12_dev_20261123_integration`. This is an isolated copy of the November 27 backup with 248 candidate masters and 14 active jobs before review. Historical resume metadata is available. The original ATS document tree was not copied. New resume versions stay in the preview's private storage. Decisions here do not propagate to the office.

**Office status** — The first request to .52 timed out. After the corrected address was supplied, repeated attempts to 192.168.1.51 on port 5432 using the authorized profile, including enforced read-only startup settings, timed out. A PostgreSQL readiness check also returned no response. No office tables or records could be verified. Do not interpret the backup counts as current office data.

The preview reads the existing private Gmail Inbox directory. A deliberate Sync Now or retry uses the real inbound authorization and shared SQLite store, even when candidate writes are local. No real synchronization was triggered during verification. The 11 already saved messages were processed into the private review copy with zero candidate registrations or employee decisions. Six looked like applications, two were company communications, one promotional and two unclassified.

## Architecture and permissions

* The generated V12 header conditionally includes the new link. The inbox uses its own lazy page and static assets. Unrelated pages never request Gmail data. The existing access, same-origin, request size and no-store controls apply. The service loads the Gmail libraries only on demand. Startup performs no OAuth or mailbox calls. Sync workers are stopped during ATS shutdown.
* The `intake/inbound` package incorporates the working Phase 1 Python import services. The standalone UI, web server and interactive OAuth flow are excluded. Keep the standalone project as the reference for synchronization changes. The integrated API has no OAuth enrollment or send endpoint. It accepts only the inbound read-only scope, checks the saved mailbox binding and validates the profile before reading. Changing or renewing the account is an administrator operation.
* Both implementations lock the same private `gmail_inbox/inbox.lock` during synchronization and token refresh. Keep exactly one configured data directory and secrets directory per mailbox on one machine. Only the integrated service should be started in production. Never run a second copy using different credentials against the same database. Last 24 Hours, Since Last Successful Sync, inclusive IST custom ranges, UTC epoch matching, gap reporting, failure retries and history use the Phase 1 rules. A custom range never advances the regular checkpoint. The authorization indicator reflects local configuration. A sync verifies connectivity.
* A bounded header pass makes newly saved mail visible. Process Pending Emails classifies ten messages per request. The UI continues until clear. Search uses PostgreSQL metadata and SQLite FTS for body queries of three or more characters. Bodies are displayed as inert text, with remote images and scripts blocked. Preview uses the existing bounded PDF/DOCX parser on demand. Only verified readable PDF/DOCX review files can be downloaded. Quarantined files remain private. All Emails counts unique messages. Separate applications for different resumes can make the number of review rows larger. Additional filters refine the counts.
* Candidate edits refresh matching. The existing profile, identity, version, transaction and eligibility checks remain authoritative. A single recognized resume may be proposed for a new candidate. The confirmation identifies any attachment to save. Existing profiles require a separate explicit selection and approved changes. Save & Next confirms the selected JD assignment when a JD is selected, otherwise it saves to the talent pool. Rejection is JD-specific. No automatic email or stage promotion occurs.
* Acquisition data in the existing intake payload and decision ledger includes the original and corrected source, Gmail Inbox channel, message reference, received time, role, selected JD, candidate ID, reviewer, decision time, action and associated resume ID. Existing master source data stays unchanged on link. No new database objects are required beyond Phase 2.
* Outside the explicit loopback preview, V12 editing access is required **plus** an individual mailbox key over HTTPS. LAN access and a declared employee name alone cannot grant mailbox access. The server maps the key to its audit name and grants. The session cookie is Secure, HttpOnly, SameSite Strict, scoped to the intake API, and expires after four hours or a service restart. Use the Lock inbox control on shared workstations. Use one worker. A plain HTTP LAN connection cannot unlock real mailbox access.

| Permission | Scope |
| --- | --- |
| applications | See candidate messages deliberately released by a mailbox reviewer, including text previews |
| mailbox | Together with applications, read all messages and process pending mail. A reviewer with register may release a checked message and attachments using Save draft. |
| sync | Start manual sync, retry or rerun and inspect history |
| download | Download validated review files for messages already visible |
| register | Save drafts and decisions, create or link candidates, update approved fields and add resume versions |
| assign | In addition to register, assign a candidate to the initial JD pool |
| OAuth administration | Outside the employee UI, restricted to the service administrator |

## Windows deployment after approval

1. Resolve office connectivity and verify the endpoint. In a separate private process set the existing PostgreSQL V12 settings for the confirmed server, database and schema. Keep the current TLS, LAN and employee controls. Set `JOBMITRA_CANDIDATE_INTAKE_ROOT` to the private absolute path containing `mailbox.json`, `inbox.sqlite3` and `emails`. Run `python -m jobmitra.modules.ats_v2.intake.verify` with the project source on the import path. This checks read-only mode and returns only aggregate comparisons. Stop if the schema or office profile differs. Obtain specific migration approval before any live DDL.
2. Back up PostgreSQL, documents and the private inbox, including a consistent SQLite backup. Stop the standalone sync service and coordinate the existing ATS service stop. Reuse the Phase 2 tables if both are valid. If neither exists, review [intake.sql](../../src/jobmitra/modules/ats_v2/intake/intake.sql), substitute the approved identifier for `__V12_SCHEMA__` in a private copy and apply it once as the migration owner with `psql -X -v ON_ERROR_STOP=1 -f reviewed-intake.sql`. A partial installation requires reconciliation. Verify schema usage, queue SELECT/INSERT/UPDATE, decision SELECT/INSERT and sequence USAGE for the application role. No additional migration is needed for this correction.
3. Install the reviewed ATS branch in the existing service directory with its locked dependencies and IANA timezone data for Asia/Kolkata. Keep the existing NSSM LocalSystem identity, private NTFS storage, existing ATS document roots and outbound settings. Set `JOBMITRA_GMAIL_INBOX_SECRETS` to a dedicated absolute folder ending in `gmail_inbox` outside all repositories and web roots. Restrict mailbox data and secrets to the service identity and authorized administrators. Do not reuse Email Studio credentials or tokens.
4. Use the Phase 1 Desktop authorization flow on a controlled workstation for a new or renewed read-only grant. Under the service identity provision the separate inbound `credentials.json` and `token.json` through the existing Windows `gmail_windows.Vault(storage="dpapi").publish` enrollment interface with the approved OAuth objects. The vault refuses overwrites. Use a newly protected directory and a coordinated switch for renewal. Never put OAuth values in command arguments or logs. Plaintext Windows files are refused. Preserve the original mailbox binding and optionally pin `JOBMITRA_GMAIL_INBOX_EXPECTED`. Set `JOBMITRA_GMAIL_INBOX_MAX_MB` if the existing deployment uses a different limit. Windows vault enrollment and NSSM operation still require verification on the target host.
5. Keep `JOBMITRA_GMAIL_INBOX_PREVIEW=false` and local direct editing disabled. Provision private setting `JOBMITRA_GMAIL_INBOX_USERS` as a JSON object keyed by unique employee audit name. Each value has `sha256` containing the lowercase SHA-256 hex digest of a unique random mailbox key and `permissions` containing an array of the grants above. Issue each key privately from at least 32 random bytes. Do not use passwords, shared keys or dropdown identities. Missing configuration denies access. Require a trusted HTTPS origin for the existing ATS on port 8000 before exposing private messages to staff. Keep the existing network boundary intact.
6. Start only the existing Jobmitra NSSM service with the updated backend and generated assets and one Uvicorn worker. Check access denial, headers, the existing Candidate Desk and Email Studio, saved mail and a small authorized sample before enabling routine sync. No scheduling is installed.

## Rollback

Stop writes and back up the two intake tables and sequence. Unset the intake root and restart to disable this module while retaining history. For a Phase 2 code rollback keep the inbox root unset until mailbox permissions have been reassessed. Returning to older software without the extension requires moving the two tables to a restricted retention schema before restart. Review [retain.sql](../../src/jobmitra/modules/ats_v2/intake/retain.sql) and [restore.sql](../../src/jobmitra/modules/ats_v2/intake/restore.sql), replacing both schema placeholders with reviewed identifiers. The owned sequence follows its table. Re-enable the compatible binary after restoring retained tables. Never remove legitimate candidate, document, financial, recruitment or membership history. Hand synchronization back to the standalone application only after the integrated worker has stopped and the appropriate private authorized token format is available.

The migration, retention and restoration were rehearsed only in isolated PostgreSQL. The retention round trip preserved six synthetic applications, a decision and the sequence position. The old and new table inventories validated. Restarting the browser test service preserved the decision.

## Verification and limits

* The local 11-message header pass took 7 ms. Processing ten messages took 878 ms and the remaining one 207 ms. Listing took 9 ms. Peak RSS was 90.5 MiB for the parent and 39.1 MiB for the largest parser child. This is a small Mac sample. Windows throughput and network latency remain unmeasured.
* 51 inbox tests passed, including 28 integrated synchronization cases and 23 intake cases. This covers authorization and privacy, headless ingestion, history and overlap, role checks, concurrency, retry, versioning, transaction failure, multiple applications and persistence. The test client emitted a deprecation warning.
* The selected Python regression suite had 450 passes, nine failures and one skip. The unchanged Phase 2 checkpoint had 419 passes, the same nine failures and one skip. Failures cover approved UI expectations, the stage clone fixture, two Gmail mode fingerprints, three attachment-required template cases and two email workspace expectations. The skip concerns a PostgreSQL-only DDL rehearsal on SQLite. The JavaScript suite had 222 passes and the same three failures on both revisions, covering the direct-send allowlist, scheduling HTML and a late snapshot. No new failures were observed. The generated UI byte comparison, Ruff and JS syntax checks passed. Existing recruitment, onboarding, payments and email tests were included. The complete regression suite is not green.
* Browser checks on port 8000 used synthetic fixtures and simulated Gmail responses. Tests included top-level navigation, all three modes and history, review and resume preview, identity comparison, JD suggestions, filtered editing, confirmation, Save & Next, reprocessing, Candidate Desk and original version history, the initial JD pool, restart and Email Studio navigation. Real mail checks returned only aggregates. Live Gmail sync, office mutations, production migration, sending and deployment were excluded.

## Changed files

The 37 files below are relative to the integrated ATS worktree.

- `docs/gmail-inbox/README.md`
- `docs/gmail-inbox/duplicate.png`
- `docs/gmail-inbox/history.png`
- `docs/gmail-inbox/inbox.png`
- `docs/gmail-inbox/jobs.png`
- `docs/gmail-inbox/review.png`
- `scripts/build_approved_v12.mjs`
- `scripts/preview_gmail_inbox.sh`
- `src/jobmitra/core/config.py`
- `src/jobmitra/main.py`
- `src/jobmitra/modules/ats_v2/intake/extraction.py`
- `src/jobmitra/modules/ats_v2/intake/inbound/__init__.py`
- `src/jobmitra/modules/ats_v2/intake/inbound/config.py`
- `src/jobmitra/modules/ats_v2/intake/inbound/gmail.py`
- `src/jobmitra/modules/ats_v2/intake/inbound/mime.py`
- `src/jobmitra/modules/ats_v2/intake/inbound/ranges.py`
- `src/jobmitra/modules/ats_v2/intake/inbound/store.py`
- `src/jobmitra/modules/ats_v2/intake/inbound/sync.py`
- `src/jobmitra/modules/ats_v2/intake/mail.py`
- `src/jobmitra/modules/ats_v2/intake/matching.py`
- `src/jobmitra/modules/ats_v2/intake/permissions.py`
- `src/jobmitra/modules/ats_v2/intake/queue.py`
- `src/jobmitra/modules/ats_v2/intake/restore.sql`
- `src/jobmitra/modules/ats_v2/intake/retain.sql`
- `src/jobmitra/modules/ats_v2/intake/review.py`
- `src/jobmitra/modules/ats_v2/intake/router.py`
- `src/jobmitra/modules/ats_v2/intake/source.py`
- `src/jobmitra/modules/ats_v2/unified_router.py`
- `src/jobmitra/static/ats_v2/approved-api.mjs`
- `src/jobmitra/static/ats_v2/candidate-desk.mjs`
- `src/jobmitra/static/ats_v2/inbox-sync.mjs`
- `src/jobmitra/static/ats_v2/intake.css`
- `src/jobmitra/static/ats_v2/intake.mjs`
- `src/jobmitra/templates/v12/approved.html`
- `src/jobmitra/templates/v12/intake.html`
- `tests/test_inbox_sync.py`
- `tests/test_intake.py`
