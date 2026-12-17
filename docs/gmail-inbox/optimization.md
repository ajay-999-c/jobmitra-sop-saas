# Gmail Inbox review workflow

17 December 2026 · Jobmitra V12 · `feature/gmail-inbox` · [Open the local inbox](http://127.0.0.1:8000/workspace-v12/gmail-inbox)

## Review environment

The integrated worktree is `/Users/mac/Documents/jobmitra/sop-pipeline-gmail`. Its starting commit `13b272c` contains Phase 2 `c301f00` and the integrated Gmail module. The main worktree was at `c97b0b0`. The original main project, Phase 2 worktree, untracked HTML reference, standalone importer and its working changes were preserved. The inbox continues to use a dedicated template and lazy module under the generated V12 navigation. No new framework, employee login, proxy, scheduler or production service was added.

The office inspection could not connect. Both the supplied 192.168.1.52 and the previously confirmed 192.168.1.51 timed out on port 5432 with read-only startup settings for jobmitra_app and jobmitra_dev. **The office schema, permissions, row counts and performance are unverified.** All database mutation tests used a disposable local PostgreSQL 18 cluster, including a restore of the November 27 data and separate synthetic browser schemas.

The manual review process uses the existing isolated `inbox_review` database, Unix socket port 54833, schema `jobmitra_v12_dev_20261123_integration`. That copy had 248 candidate masters and 14 active JDs before review. The historical ATS document tree was not copied. New candidate decisions and resume versions stay local. The inbound account, existing SQLite history and email directory are shared with the standalone reference. **Sync Now, retry and range rerun contact real Gmail with the saved read-only grant.** Browser verification of those actions used a simulator. The real preview was checked with GET requests only. It loaded 11 existing review rows, six applications and all six corresponding original message texts. Authorization and the regular checkpoint were present. No outgoing email or real synchronization was triggered.

To restart on this prepared Mac after the foreground server has stopped, run

```sh
cd /Users/mac/Documents/jobmitra/sop-pipeline-gmail
./scripts/preview_gmail_inbox.sh
```

The script checks port ownership, starts the prepared preview cluster if needed, disables outgoing Gmail and binds to loopback. Keep the shared preview cluster running while another local preview uses it.

## Employee workflow

[Previous UI](optimized/before.png) · [Current inbox](optimized/review.png) · [Three selected JDs](optimized/multi.png) · [Profile comparison](optimized/duplicate.png) · [Resume](optimized/preview.png) · [Reject](optimized/reject.png) · [Saved statuses](optimized/statuses.png) · [Sync history](optimized/history.png) · [Mobile](optimized/mobile.png)

All screenshots show synthetic mail. The supplied `Jobmitra-Gmail-JD.html` was rendered in Chromium and compared at 1440 × 900. The toolbar, continuous 26/35/39 desk, four tabs, two-column details, inline JD choices and footer follow the supplied layout. The ATS header retains the current reviewer and local preview indicator. The production view adds real file access, permissions, decision history, filters and identity checks. Narrow screens stack the panes and keep actions below the fields.

* All, Pending, Done and Others count visible review rows under the active filters. One message with multiple distinct resumes may have multiple review rows. The separate total in the API counts unique messages. Historical ON_HOLD applications appear in Pending with their edits intact. Staff can finish their review directly. New Hold decisions are refused at the permission boundary.
* More details contains source, professional fields, classification, validated attachment selection and draft controls. The inbox now follows [ATS workspace authorization](README.md#architecture-and-permissions) for all types of mail. Non-application mail shows a reclassification action. The original text is rendered through DOM text nodes. No remote email markup or tracking resources are loaded.
* The top three matching JDs are shown where there is evidence. All Active JDs searches by title, company, location and code. No JD is preselected on new reviews. Stable IDs survive search, ranking and draft restoration. Existing membership and allocation restrictions are shown. Missing or blocked selections require correction before assignment. Matching fields trigger a 275 ms debounce. Profile updates require explicit field selection and confirmation.
* Reject can exclude unrelated mail or retain a genuine profile while rejecting the selected roles. No blacklist or new membership is created by rejection. Save with no jobs stores the candidate. Save with jobs adds them to the initial pools. The next pending item is selected within the current filters, including across pages and wraparound. A failed save leaves the form and choices in place.

## Storage and migration analysis

| Requirement | Existing storage and change |
| --- | --- |
| Mail registry | Protected SQLite `gmail_messages` already has UNIQUE(mailbox,gmail_id). Attachment parts are unique within a message. Gmail internalDate controls receipt and IST date filters. Thread, local ID and actual import time remain available. Raw bodies and files stay in private storage. |
| Shared review | PostgreSQL `candidate_intake` has UNIQUE(mailbox_key,gmail_id,slot), revision, received, duplicate, status, linked candidate and reviewer. Existing JSONB holds extraction, source, corrections, draft, selected IDs, resume reference and completion. Slots follow stable attachment order with repeated resume digests collapsed. No second registry is required. |
| Dates | Received and import times are distinct from canonical candidate creation and the decision ledger time. A labelled offset-bearing ISO portal timestamp from a recognized portal is retained separately when unambiguous and no later than receipt. Unverified dates are not inferred. Legacy rows can get import metadata on review. UTC is used for storage and IST for display. |
| Assignment | `jd_candidates` and canonical recruitment events retain each independent membership. The first JD remains in the existing nullable job_id column for earlier consumers. All IDs are in the payload. The decision ledger records each JD code, ID, outcome and membership ID, together with the candidate, reviewer and time. |
| Audit and retry | `intake_decisions` has a unique request UUID and unique application/revision pair. The action fingerprint protects replay. Previous status, resulting status, reviewed changes, source and linked resume are saved in the transaction. |
| Resume versions | Only validated files can be linked. The existing original version is reused by checksum. A versioned text cache under the private inbox parsed directory avoids repeat extraction. The source is revalidated even on a hit. A read-only cache or a parser version change can require parsing again. |

**No new PostgreSQL migration or index is needed on a valid Phase 2 installation.** Its queue, contact, cursor and unique indexes remain in place. EXPLAIN on the small local restore used a sequential scan and sort for the mailbox list. That sample does not justify another index. Follow the [Phase 2 installation and permissions instructions](README.md#windows-deployment-after-approval) if the two intake tables are absent. A partial installation requires reconciliation.

The only additive schema change is a nullable actor column in the private SQLite run history. The integrated worker checks for it under the exclusive lock on the first explicit sync. Existing run rows retain their history with an unknown actor. An administrator preparing an offline copy can inspect `PRAGMA table_info(gmail_sync_runs)` and, only if absent, apply

```sql
ALTER TABLE gmail_sync_runs ADD COLUMN actor TEXT;
```

### Synchronization and recovery

Since Last Successful Sync is the default. The first interval starts 24 hours before the captured start time. A subsequent request starts at the last completed regular endpoint with no duration cap. An interrupted first run retains its lower bound. Gmail epoch searches are padded and filtered by internalDate in bounded 24-hour batches. Custom end minutes include the last millisecond up to the captured time. Custom imports, retries and historical reruns leave the regular checkpoint intact. A partial or interrupted regular run cannot advance it. Sync History shows the newest runs first. Retry Failed Items appears for outstanding ingestion failures.

Durable SQLite ingestion and its checkpoint are independent of PostgreSQL projection. After ingestion the same worker reconciles queued or new receipts in batches of ten, even if the browser closes. The shared mailbox lock protects against overlapping workers. A PostgreSQL outage leaves committed receipts recoverable by the next sync or Filters → Process Pending Emails. Manual recovery also scans headers in pages of 100 for missing projections. Existing rows are preserved on conflict. Filter by Processing failed and choose an affected row for individual retry. Processing never registers candidates.

### Atomic save

One request validates the entire selection, locks active JDs and companies in stable order, checks existing membership and eligibility, and rechecks identity and revision. The canonical registration or link, explicitly approved updates, validated resume and each canonical pool association share a single V12 writer transaction. Each membership uses its own deterministic receipt key. A failure rolls back every write and cleans unpublished resume data. The UI suppresses repeat submissions. The API returns per-JD outcomes and replays a successful request safely. Selection is bounded at 100 JDs per request.

## Measurements and verification

Five Chromium runs per build on this Mac with the same six-message, four-job synthetic fixture and loopback PostgreSQL. Values are medians in milliseconds. The first usable page measurement includes navigation through visible candidate inputs. Selection includes clicking and waiting for the expected contact. Reselection uses warm server and browser caches with a fresh authorized detail read. The warm recommendation measurement is the check API round trip including comparison. It excludes typing debounce and paint. Search includes debounce and selected detail rendering.

| Operation | 13b272c | Updated | Target |
| --- | ---: | ---: | ---: |
| Usable page | 55 | 55 | 1,000 |
| Select a different application | 54 | 58 | 500 |
| Reselect previous application | 62 | 67 | 200 |
| Warm recommendation API | 6 | 6 | 300 |
| Search | 399 | 217 | 500 |

The first navigation took 198 ms before and 233 ms after. Search improved by 182 ms in this fixture. Selection was slightly slower. These observations do not establish Windows performance, large-mailbox throughput or concurrent office latency. The real preview's initial browser requests were access, sync status, one summary page and one selected detail. There were no full-workspace requests. List queries return up to 25 summaries without ranking every row, fetching bodies or parsing resumes. Compiled JD projections are keyed by current matching inputs. Navigation disregards stale responses.

| Test set | Baseline | Updated |
| --- | --- | --- |
| Focused sync and intake | 51 passed | 58 passed |
| Selected Python regressions including focused tests | 627 passed, 9 failed, 20 skipped | 634 passed, 9 failed, 20 skipped |
| npm run test:js | 222 passed, 3 failed | 222 passed, 3 failed |

The failure names matched. Python failures concerned the approved CSS expectation, two Email Studio expectations, a PostgreSQL staging clone fixture, two Gmail fingerprints and three attachment-dependent templates. JavaScript failures concerned the direct-send allowlist, scheduling markup and a late snapshot. Skips included PostgreSQL staging prerequisites, native Windows and an SQLite DDL rehearsal. The selected suites included registration, JD workflows, onboarding, payments, email, permissions and resume storage. Ruff, JavaScript syntax, diff checks and the canonical V12 generated-file comparison passed.

* Offline tests covered a 66-hour gap, historical boundaries, first-run interruption, concurrent workers, overlapping imports with 100 then 120 messages yielding 70 duplicates and 150 unique, quarantine, actor history, cache reuse, cross-store recovery, stale revisions, two simultaneous reviewers and 26-row wraparound. Failure on the third membership left no candidate, membership, decision or published resume. Retrying the same request produced one candidate, one version and three memberships.
* Chromium on port 8000 verified simulated sync, automatic processing, custom overlap, invalid dates, unchanged checkpoint, newest history, three selected JDs through search and edits, resume text, profile matching and Already Added, validation recovery, no-JD and single-JD saves, both rejection paths, auto-advance, filters, persistent colours, reload and delayed selection responses. Widths tested were 1440, 1024, 850, 390 and 320 pixels. The restore rehearsal preserved seven applications, five decisions and sequence position seven. The four recorded membership references resolved. After restart the API still showed five completed reviews, one pending, one other and two sync runs.

## Windows rollout and rollback

1. Confirm the office host, schema, role, schema version and privileges through enforced read-only inspection. Obtain approval for any live DDL. Back up PostgreSQL, private SQLite including committed WAL data, documents, mailbox binding and service configuration before release.
2. Follow the [existing Windows runbook](README.md#windows-deployment-after-approval) for V12 settings, existing transport and workspace access controls, the protected inbound DPAPI vault and separate outbound credentials. Keep local preview and direct editing off. Use the existing one-worker NSSM service on port 8000. Stop any standalone worker before handing over sync ownership. No new dependency is required.
3. Check the generated files with `npm run check:v12` before packaging. Roll out the tested branch only after approval. Verify denied access, authorized ATS editing, stored mail, history and existing ATS workflows before any approved small manual sync. Windows, NSSM, DPAPI enrollment and live office throughput were not tested here.
4. For rollback stop writes, preserve the latest backups and disable intake by unsetting its root before restarting the prior build at `13b272c`. Keep the nullable SQLite column and all JSONB, membership and decision records. The older UI understands only the first JD, so keep inbox review disabled until multi-JD compatibility is confirmed. For pre-Phase 2 binaries use the [tested retention and restoration procedure](README.md#rollback). Never roll back genuine candidate records or financial history. Only one worker may own the shared mailbox.

## Changed file inventory

All paths are relative to the integrated worktree.


- `docs/gmail-inbox/README.md`
- `docs/gmail-inbox/optimization.md`
- `docs/gmail-inbox/optimized/before.png`
- `docs/gmail-inbox/optimized/duplicate.png`
- `docs/gmail-inbox/optimized/history.png`
- `docs/gmail-inbox/optimized/mobile.png`
- `docs/gmail-inbox/optimized/multi.png`
- `docs/gmail-inbox/optimized/preview.png`
- `docs/gmail-inbox/optimized/reject.png`
- `docs/gmail-inbox/optimized/review.png`
- `docs/gmail-inbox/optimized/statuses.png`
- `src/jobmitra/modules/ats_v2/intake/document.py`
- `src/jobmitra/modules/ats_v2/intake/extraction.py`
- `src/jobmitra/modules/ats_v2/intake/inbound/ranges.py`
- `src/jobmitra/modules/ats_v2/intake/inbound/sync.py`
- `src/jobmitra/modules/ats_v2/intake/mail.py`
- `src/jobmitra/modules/ats_v2/intake/matching.py`
- `src/jobmitra/modules/ats_v2/intake/permissions.py`
- `src/jobmitra/modules/ats_v2/intake/queue.py`
- `src/jobmitra/modules/ats_v2/intake/review.py`
- `src/jobmitra/modules/ats_v2/intake/router.py`
- `src/jobmitra/modules/ats_v2/intake/source.py`
- `src/jobmitra/static/ats_v2/inbox-sync.mjs`
- `src/jobmitra/static/ats_v2/intake.css`
- `src/jobmitra/static/ats_v2/intake.mjs`
- `src/jobmitra/templates/v12/intake.html`
- `tests/test_inbox_sync.py`
- `tests/test_intake.py`
