# Candidate Intake | Phase 2

Local implementation on `feature/candidate-intake`, based on `c97b0b0`. Verification date 17 December 2026. **Office validation is outstanding.** Connections to the requested service at 192.168.1.52 and the authorized configured fallback at 192.168.1.51 timed out on port 5432. Both were configured for read-only sessions from connection startup. No office results, writes, migration, email delivery, push or deployment are claimed.

[Queue](queue.png) · [Review and matching](review.png) · [Profile comparison](compare.png) · [Narrow screen](mobile.png). All screenshots use synthetic accounts, documents, companies and JDs.

## What was inspected

The standalone importer maintains a mailbox lock, SQLite message and attachment rows, sync runs, failed items and a regular checkpoint. The importer pages Gmail using epoch windows, checks internalDate, validates and hashes local files and writes a plain-text rendition for HTML-only mail. Its existing UI and local APIs handle manual sync, retries, history, review and attachments. Intake reads committed local data only. It neither invokes those APIs nor needs OAuth or Gmail connectivity.

The boundary is the private local data directory. A read-only, query-only SQLite connection scopes messages to the locked mailbox. Only local message text and eligible attachment bytes are read. Absolute child paths, traversal, links and checksum mismatches are refused. Text is rendered with DOM text nodes. Raw HTML, remote content and document viewers never run in the review page. The server must be trusted to read this private directory. Its service account should have only the required read permissions, separate from the importer's secrets.

The ATS already has normalized candidate fields, reviewed profile versions, candidate registration, original resumes, parsed documents, request receipts, recruitment history and allocation eligibility. Candidate Desk uses vanilla JavaScript over the approved V12 assets. The optional link is installed by the existing desk module after authorization. The dedicated page uses small V12 endpoints and no workspace bootstrap. No generator, third-party dependency or new service is required.

## Aggregate mailbox analysis

The 11 messages already stored locally included four gmail.com senders, two foundit.in senders and five other senders. Source labels were Direct Gmail 4, Foundit 2, Other 1 and Unknown 4. Six validated PDF files were recognized as resumes. All six quarantined PNGs were inline images. There were no real DOCX examples.

| Classification | Count |
| --- | ---: |
| Direct application | 4 |
| Job portal application | 2 |
| Company communication | 2 |
| Promotional | 1 |
| Unclassified | 2 |
| Resume update | 0 |
| Candidate follow-up | 0 |

Nine of 11 received a specific category (82%). This measures rule coverage. Six appeared to be applications. The two unclassified messages remain reviewable. Sender domain alone cannot prove intent. Company/bulk profile wording, marketing unsubscribe text and a security notification illustrate the need for manual review.

Foundit samples used a pipe-delimited application subject with a candidate and role, a personal Reply-To and employer-written job copy after a greeting. The parser uses that observed structure and avoids inferring an application ID from unrelated numbers. Naukri, Indeed, LinkedIn, Apna and forwarded applications lacked confirmed real samples. Their handling is **unverified** on real mail. The generic fallback uses address checks, explicit labels and resume evidence. It makes no assumption about portal HTML. Forwarded headers and common signature, disclaimer and job-description sections are excluded heuristically. Review unfamiliar layouts and conflicts before saving.

| Field | Present among 6 apparent applications |
| --- | ---: |
| Received time, source, resume reference | 6 each |
| Primary email, mobile, skills | 6 each |
| Full name | 5 |
| Applied role | 4 |
| Alternative email, alternative mobile | 0 each |
| Current location, preferred location | 0 each |
| Current designation, employer | 0 each |
| Total experience, relevant experience | 0 each |
| Education, preferred role | 0 each |
| Current CTC, expected CTC, notice days, portal application ID | 0 each |

One primary email had conflicting evidence. Presence is not proof of accuracy. Missing labels and free-form resumes often leave fields blank. Original evidence, normalized values, confidence, conflicts and corrections are separated. Additional contact, role, relevant experience and portal fields that have no matching master column stay in intake. Experience uses ATS years and exact whole months when representable. Salary amounts require a reviewed period for registration.

## Processing and decisions

* Process new emails reads up to ten messages per request in local insertion order, including historical backfills. The browser can continue with another batch. A batch commits all its review slots together. A mailbox, Gmail ID and slot are unique. The intake cursor is independent of Gmail sync. A failed source read becomes an individually retryable record. Keep the same SQLite history and mailbox binding when relocating the importer.
* The parser uses the ATS upload validator, labelled document parser, header identity parser and field validators. PDF and DOCX text extraction runs separately with a ten-second timeout and bounded text, up to twelve PDF pages. Linux also limits child address space. Windows has no equivalent hard memory cap here. There is no OCR. Unusable, encrypted, empty, ambiguous, unrelated and quarantined documents remain for review. Inline images are excluded. Reviewers explicitly choose a file. Multiple distinct recognized resumes generate independent slots. ATS originals keep their own versions.
* The restored November 27 development schema had **248 candidates and 14 active JDs** before fixtures. No apparent applicant matched an existing master in the comparison. That is six provisional new candidates, zero existing, zero possible and zero split identities against that snapshot. No real candidate was registered. Synthetic tests covered exact email/mobile, pending overlaps, a split identity and multiple applications. Candidate code and normalized contacts are strong signals. A resume hash, related application or similar name with matching employer prompts review. Name alone never merges records.
* Actual active jobs with active companies are projected using the ATS job serializer. Cached token maps are keyed by the entire scoring projection. Review, list and save refetch active data. The suggested JD filter searches the last stored top-five snapshot. Recheck matches after edits. An exact JD reference ranks first. Role 30, required skills 30, experience 15, location 10, salary 10 and qualification 5 give a maximum of 100. Unknown factors earn no points and reduce coverage. Alias matches earn partial role credit. Compensation compares requested pay to the employer ceiling after period conversion. Scores use professional evidence only. They cannot reject, register, change stage or override eligibility. Three applications had suggestions (five, four and two). Three had no role or skill match. Manual search includes all active JDs.
* Reviewers use the existing V12 editing capability, same-origin checks and declared name. The audit records role, declared reviewer, timestamp, decision, application, source reference, corrections and linked IDs. A shared capability does **not** independently authenticate a person's name. Verify that every enabled operator may see the mailbox before activation.
* Registration, selected updates, resume publication, eligibility, initial POOL membership and audit share the V12 serialized writer transaction. Row and profile revisions protect simultaneous reviews. Replaying a decision key with the same payload returns its saved result. Different payloads conflict. Changed jobs are checked and locked again. The existing association service and recruitment ledger remain authoritative. JD-only rejection keeps the candidate and prior memberships. Non-candidate decisions create no master. A failed transaction removes only a provably unreferenced published file. After a process crash or uncertain commit, reload the decision history and reconcile retained files against storage records before any cleanup.

## Verification

The aggregate-only command measured **1.19 seconds** to read the 11 messages, parse six PDFs and compare against the local restored database. Peak RSS on the Mac was 90.5 MiB for the parent and 38.9 MiB for the largest child, measured separately. This is a small local sample, without office network latency or production Windows load testing. The page requests 25 rows at a time and loads preview text on demand.

* All 20 intake tests passed with a disposable, Unix-socket-only PostgreSQL restore. Tests cover classification, forwards, generic Naukri, observed Foundit format, body-only and resume-only applications, multiple files, malformed/protected documents, compensation, sparse data, identity conflicts, access control, filters, stale and concurrent reviews, idempotency, profile updates, resume versioning, POOL membership, a JD closed during review, rejection, individual retry and rollback after publication. The pre-migration check also passed locally.
* Playwright navigated from Candidate Desk, processed fixtures, previewed text, confirmed Save & Add to JD, used Save & Next and Hold, filtered suggestions, compared a prior membership and inspected a 390-pixel viewport. The trial used a separate synthetic schema on loopback. No real inbox content was displayed.
* Python comparison covered approved and unified V12, PostgreSQL, candidate registration, dashboard, documents and resumes, onboarding, payments and reconciliation, Gmail, pipeline email, workspace and office LAN. The branch had 419 passes, nine failures and one skip. The clean baseline had 399 passes, nine failures and one skip. The skipped case requires a PostgreSQL DDL transaction in the SQLite onboarding fixture. The test client emitted an existing deprecation warning. The same nine test IDs failed at baseline. They concern the approved layout, server-side stage cloning, two Gmail mode fingerprints, three attachment-required template cases and two email workspace expectations.
* JavaScript had 222 passes and three failures on both revisions. The same failures concerned the direct-send template allowlist, scheduling HTML and a late pre-mutation snapshot. The generated V12 byte comparison, changed Python lint and JavaScript syntax checks passed. Standalone importer tests passed 41/41. These results leave the broader regression suite partially failing. No real outbound mail was sent.

## Changed files

Paths below are relative to the ATS repository. The standalone application and the original ATS checkout were preserved.

| Directory | Files |
| --- | --- |
| `src/jobmitra` | `main.py`, `core/config.py` |
| `src/jobmitra/modules/ats_v2` | `candidate_profiles.py`, `postgres.py`, `resumes.py`, `unified_router.py` |
| `src/jobmitra/modules/ats_v2/intake` | `__init__.py`, `document.py`, `extraction.py`, `intake.sql`, `matching.py`, `queue.py`, `review.py`, `router.py`, `rules.json`, `source.py`, `verify.py` |
| `src/jobmitra/static/ats_v2` | `approved-api.mjs`, `candidate-desk.mjs`, `intake.css`, `intake.mjs` |
| `src/jobmitra/templates/v12` | `intake.html` |
| `tests` | `test_intake.py` |
| `docs/candidate-intake` | `README.md`, `queue.png`, `review.png`, `compare.png`, `mobile.png` |

## Activation after approval

1. Confirm the correct office endpoint and take reviewed database and resume backups. Use the existing private settings and existing V12 PostgreSQL safeguards. Keep credentials out of source control. Verify that the full profile, receipt, resume and recruitment extensions are installed. The feature defaults to off.
2. In a separate process set `JOBMITRA_CANDIDATE_INTAKE_ROOT` to the absolute private directory containing `mailbox.json`, `inbox.sqlite3` and `emails`. Use the repository's Python 3.12 environment with `src` on the import path. Run `python -m jobmitra.modules.ats_v2.intake.verify` before migrating. It requires session and transaction read-only mode, reads up to 50 messages and prints only aggregates. A timeout or a failed read-only check leaves validation incomplete. Review counts with the office operator.
3. Only with separate migration approval, review [intake.sql](../../src/jobmitra/modules/ats_v2/intake/intake.sql). Substitute the exact approved schema for every `__V12_SCHEMA__` in a private copy. Run the transaction once as the authorized migration owner during a coordinated service stop, using a private connection profile and `psql -X -v ON_ERROR_STOP=1 -f reviewed-intake.sql`. The script adds only the application queue, decision history, sequence, constraints and indexes. Verify application-role privileges for schema usage, queue SELECT/INSERT/UPDATE, decision SELECT/INSERT and sequence USAGE. Grant only missing privileges through the database administrator. Never enable the migration automatically at startup.
4. Use the updated backend and assets together, with the root configured only for authorized instances. Verify the ATS resume storage root separately. Start through the existing V12 launcher, unlock the workspace and open **Candidate Desk → Candidate Intake**. Check a small approved sample and its eligibility before routine use. The Process button can continue through the outstanding local backlog. Gmail synchronization remains manual and independent.
5. For local test reproduction use `python -m pytest -q tests/test_intake.py`. PostgreSQL cases require a disposable restored and migrated database and role named `intake_test`, port 54832 and `INTAKE_TEST_SOCKET` pointing to a private Unix socket directory beginning with `/private/tmp/jobmitra-intake-qa-`. Without it the write tests skip. Never point the tests at an office instance.

## Rollback

Unset the intake root and restart this version to disable intake while retaining all history. For a binary downgrade stop writers and back up both tables with their sequence first. The older strict V12 inventory rejects additional tables. Have the database administrator move both tables and the owned sequence into an approved restricted retention schema, verify foreign keys and the original inventory, then restore the prior backend and assets together. Do not drop intake history or reverse legitimate registrations, memberships or resume versions as part of the rollback. Return the retained tables to the reviewed schema before re-enabling the feature.
