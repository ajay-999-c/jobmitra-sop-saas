# Phase 1 performance architecture — 8 December 2026

Status: isolated development verification; local checkpoint only. No production activation,
Windows deployment, React implementation, migration, backfill or email sending.

## Scope and evidence

Baseline: `73cfa17993efb0fe2e1000be126e574bcf361dda`, immutable tag
`pre-react-migration-2026-12-08`. Work is on `feature/performance-optimization`.
The source backup and its verified manifest remain intact.
Source ZIP SHA-256: `e9cf5ce64cc1a441cc827510e87f4b0b6902513d0d00518d0d82326644ad5941`.
The restored PostgreSQL archive SHA-256 is
`cea7ed46c2c2b9849ae12b1c37e7c2eeed46c10ce33faa74330998842fe36d3e`. The existing production
feature branch and tag were not moved.

The office audit remains the production baseline: full state 3.52 MB / 4,047 ms median;
first Candidate Desk 10,021 ms; first Company Desk 3,440 ms; warm dashboard 307 ms.
Those numbers were collected over the office network against Windows. They are **not**
directly comparable with the Mac loopback results below.

For the controlled comparison, the original commit ran on loopback 8920 and the
optimization ran on 8921, both on the same Mac, PostgreSQL 18 restored office copy,
schema, dependency environment and browser. Device: Apple M4, 16 GiB, macOS 27.0.1;
headless Chrome 158.0.8127.108, desktop 1280×720 and mobile 390×844. No simulated
network throttling, external AI service, new dependency or production load test.
Browser timings run inside the page and include readiness plus two animation frames;
CLI dispatch time is excluded. Search waits for its completed response and includes
the unchanged 300 ms debounce. These are developer-machine observations, not a
Windows capacity guarantee.

HTTP: 20 sequential requests per endpoint, persistent httpx connection, 25 ms gaps,
header and full-body timing, encoded and decoded body lengths. No concurrent load.
Browser navigation: 10 new-document runs per arm, ordinary HTTP caching enabled;
fresh-browser dashboard n=5 per arm; warm reload n=10 per arm. Nearest-rank p95 is
reported; with n=5 or n=10 it is the sample maximum, not a high-confidence tail estimate.

The HTTP corpus contained 398 candidates, 151 companies, 22 JDs and 36 resume records.
Subsequent UI verification added uniquely labelled synthetic records only to that
private restore. Both arms of each browser comparison used the same dataset.

Actual office PostgreSQL was separately checked with `default_transaction_read_only=on`:
expected database/schema, PostgreSQL adapter validation and scoped company/candidate
reads passed. At that check: 399 candidates, 151 companies, 22 JDs, 193 memberships,
2,102 recruitment events, 36 resumes, 20 payment accounts. The office was active, so
employee changes may alter those counts independently. No experimental office writes
were attempted; the read-only connection was disposed after comparison.

## Architecture and confirmed causes

Previously, entering either desk awaited `/api/v12/approved/state` before importing
its component. A directory result absent from the client master model triggered that
same global read again. The full snapshot included every candidate, every JD and
large audit JSON arrays. Event history accounted for about 73% of the audited payload.
The database's measured execution time did not justify new indexes or a new database.

Now, direct Candidate entry reads filter options and its requested search page.
Direct Company entry reads a small directory/placement summary and the selected
company's detail. Neither entry bootstraps the JD dashboard. Registration-only skill
suggestions are deferred until registration opens. Entry from an already loaded JD
reuses that mounted workspace rather than rebuilding it.

Directory rows use canonical IDs and merge into the in-memory model. Opening a full
candidate fetches that candidate's complete scoped profile, resumes, activities,
placements and recruitment history. That projection is deliberately separate from a
full JD pipeline: one candidate's membership list cannot replace the other members
of a previously loaded JD. Cached historical JDs are updated individually after a
confirmed JD refresh; unrelated history remains available. Open JD actions work even
when that JD has not previously been loaded in this browser.

JD pools load options and the selected JD. The resume register loads document metadata
only when requested. The legacy company selection dialog loads its relevant active
JDs on demand. Company eligibility preview reuses the canonical paginated search API.
No missing-entity path falls back to a full workspace read.

History remains complete and ordered by canonical server timestamps/IDs. Selected JD
and individual candidate histories are lazy/scoped, not silently truncated. A compact
wire format removes duplicate JSON aliases while retaining their values, stable round
IDs, interview events, email attempts/results, onboarding facts and placement links.
There is no new per-event pagination control or redesign: current scoped histories fit
the existing UI, and all their records remain accessible. Very large single-JD or
single-candidate histories remain a future pagination consideration.

## API contracts

| Endpoint | Contract / compatibility |
|---|---|
| Existing `/api/v12/approved/state` | Retained, same full legacy data contract; not used by normal desk navigation. |
| Existing `/api/v12/approved/search` | Existing matching, salary precision, eligibility, participation and pagination reused. |
| `/api/v12/approved/desk-options` | Source filters and server office date; `include_skills=true` explicitly requests registration suggestions. |
| `/api/v12/approved/companies-summary` | Small names/city/activity/revision directory, canonical JD summaries and placement register facts. No resume or recruitment event arrays. |
| `/api/v12/approved/companies/{UUID}/record` | Selected master fields, normalized contacts/phones/source IDs and existing canonical revision. Import source JSON and audit internals are not returned. |
| `/api/v12/approved/candidates/{id}/state` | Complete candidate-scoped snapshot; associated JDs/rounds contain only that candidate's memberships. |
| `/api/v12/approved/resume-register` | Register metadata and its candidates; private bytes remain in existing scoped downloads. |
| Existing `/api/v12/approved/jobs/{id}/state?compact=true` | Optional compact aliases; no parameter preserves legacy representation. Each representation has its own content-derived validator. |
| Existing candidate dashboard | Adds authoritative global `metrics`: linked candidates, missing skills and missing expected salary. Correct attachment-removal semantics reused. Partial browser state is never used as a global count. |

New private read responses use `private, no-store`. Existing permission checks,
same-origin protection, document ownership, file validation and canonical business
services remain in force. No API was replaced with a second registration/search system.

## Consistency, refresh and dependencies

Identical concurrent GETs share an in-flight request and receive independent result
objects. A mutation invalidates reads at submission and confirmation. Earlier responses
cannot overwrite newer versions; obsolete directory/profile selections are discarded.
Older candidate timestamps cannot overwrite newer entities. There is no browser
localStorage, IndexedDB or persisted private draft/cache added by this work.

One visibility-aware synchronization owner serves the active workspace. JD polling
keeps conditional ETags and 304 responses. Candidate and company polls use their scoped
reads; unchanged data does not rebuild the view. A 32.0-second Candidate idle sample
performed two scoped polls and produced **zero DOM mutations**. Inactive modules do not
poll. Registration and active edits suppress passive refresh; dirty company inputs and
existing JD conflict/review handling are retained. Cache freshness is bounded by the
15-second active poll and explicit navigation/read-back; this is not instantaneous
cross-employee push synchronization. Mutations remain authoritative on the server.

A second-client registration became visible through the active directory poll. Reusing
its request key returned the same candidate ID. ResourceTiming found zero overlapping
identical reads in that scenario. Browser tests also confirmed complete company directory
rehydration after a scoped JD visit, existing active-JD/eligibility badges, Overview and
Back to JD context, and preserved unsaved company inputs.

The pure email-history projection moved into a small module. Gmail sending controls and
recipient-editor code are no longer imports of the general workspace API. Fresh dashboard
runs loaded those two Gmail modules in the baseline and neither in the optimized arm.
The existing email composer, payment/onboarding screens and document workspaces remain
lazy. Email wording, signatures, recipient validation, duplicate-send protection, OAuth,
DPAPI and document-storage security are unchanged.

## Controlled browser results

Values are median / observed p95 in milliseconds. Each ordinary navigation row has n=10
per arm. The first desk entry means its first mount in a new document, not a warm remount.

| Interaction | Unchanged checkpoint | Optimized |
|---|---:|---:|
| Initial dashboard in navigation runs | 257.6 / 296.1 | 49.3 / 128.7 |
| First Candidate Desk | 327.0 / 519.3 | 58.2 / 97.1 |
| First Company Desk | 323.0 / 373.8 | 40.8 / 73.7 |
| Cached Candidate navigation | 35.3 / 36.5 | 35.2 / 36.9 |
| Search including debounce | 352.5 / 369.6 | 353.0 / 370.9 |
| Fresh browser dashboard (n=5) | 116.1 / 203.2 | 102.4 / 136.1 |
| Warm dashboard reload (n=10) | 52.7 / 62.6 | 49.5 / 54.5 |

All stated timing targets passed in the controlled Mac environment. Native Windows/LAN
targets remain unverified. Cached navigation was already fast; its result is essentially
unchanged. Search remains dominated by the existing debounce, so no search speedup is claimed.

In the representative navigation run, from startup through Candidate then Company:

| Cumulative reads / transfer | Baseline | Optimized |
|---|---:|---:|
| Full-state calls after Candidate entry | 1 | 0 |
| Full-state calls after Company entry | 2 | 0 |
| API requests through Candidate entry | 4 | 4 |
| API requests through Company entry | 6 | 6 |
| Encoded API bytes through Candidate entry | 3,636,135 | 19,609 |
| Encoded API bytes through Company entry | 7,247,110 | 33,979 |

These counts include the initial dashboard/access reads; they show smaller reads rather
than a misleading claim that all requests disappeared. The latest source additionally
defers registration suggestions and skips dashboard reads on direct desk URLs. The earlier
office audit saw two full-state reads even on first Candidate entry when another employee's
new record was absent from the master model; that fallback has been removed.

## Controlled HTTP results and payloads

Median / p95 in ms, n=20 per endpoint per arm. Ordinary API rows below have the same service
logic except the explicitly noted dashboard aggregates. Compression is enabled only in
the isolated optimized app. Differences of a few ms on unchanged services are noise or
compression overhead, not claimed query improvements.

| Module / read | Baseline ms | Optimized ms | Baseline body bytes | Optimized wire bytes |
|---|---:|---:|---:|---:|
| JD dashboard | 8.65 / 13.49 | 10.47 / 11.97 | 24,792 | 7,763 |
| Candidate dashboard | 9.94 / 12.12 | 9.32 / 12.30 | 5,043 | 1,539 |
| Directory20 | 10.20 / 13.06 | 10.97 / 14.84 | 36,089 | 5,457 |
| Search Python | 10.17 / 13.17 | 10.80 / 12.70 | 12,704 | 3,009 |
| Company directory20 | 7.37 / 8.58 | 7.11 / 8.78 | 2,843 | 961 |
| Company details | 8.34 / 10.30 | 7.66 / 9.79 | 929 | 468 |
| JD pipeline | 29.55 / 33.36 | 30.95 / 36.11 | 260,603 | 25,244 |
| Candidate profile | 8.25 / 10.90 | 9.40 / 10.61 | 917 | 509 |
| Email context | 9.48 / 13.73 | 10.32 / 11.46 | 1,615 | 1,615 |
| Onboarding | 8.67 / 11.11 | 9.11 / 11.44 | 625 | 418 |
| Candidate payments | 9.13 / 11.62 | 10.09 / 11.26 | 6,083 | 1,505 |
| Company payments | 9.12 / 12.64 | 10.82 / 12.03 | 5,985 | 1,384 |
| Resume metadata | 3.82 / 5.52 | 5.61 / 7.59 | 626 | 438 |
| Proposal history | 5.45 / 13.37 | 4.93 / 11.45 | 2,992 | 1,439 |
| Full workspace | 227.89 / 285.79 | 253.69 / 305.40 | 3,548,019 | 355,139 |

The 20-row directory remained 36,089 decoded bytes (5,457 encoded) in this sample, below
100 KB; directory p95 remained below 300 ms. No required result fields were removed.
The new company summary was 37,795 decoded / 13,779 encoded bytes for the entire approved
small directory and its associated summaries. The representative candidate scoped state
was 35,635 decoded / 5,302 encoded bytes. Compact JD state was 207,395 decoded / 23,959
encoded bytes versus 260,603 decoded before alias removal. These sizes are samples, not
hard upper bounds for every possible future record.

The company directory intentionally keeps its complete small name/summary index for the
existing local search and chart UI. It does not load all master contacts or histories.
This preserves the approved interface; at a much larger company count a separately reviewed
server-search/pagination change may be justified.

## Compression and safety

`JOBMITRA_HTTP_TEXT_COMPRESSION_ENABLED=false` remains the default in Settings and both
ENV examples. The isolated optimized factory enabled it explicitly; no private ENV was
edited. Starlette gzip is reused at level 4, minimum 512 bytes, with no new package.
JSON, HTML, CSS and JavaScript were checked. PDF/ZIP, attachment/document downloads,
ranges, already encoded output, writes, error responses and cookie-setting responses are
excluded. Auth/access, remote-login and Gmail/draft-context paths are excluded. Sensitive
JSON/HTML never acquires public caching. Same-origin and authorization boundaries remain.
This is a conservative opt-in policy, not a claim that compression eliminates every possible
side channel; HTTPS/authentication deployment needs its existing review before activation.

`Vary: Accept-Encoding` is retained for encoded and identity variants. ETags become weak
semantic validators across compression, and upstream canonical comparisons are normalized.
Identity and gzip conditional JD reads both returned 304 with zero body bytes and the same
weak validator. Actual JSON content changes still produce a different content-derived tag.

The full legacy payload fell from 3,548,019 to 355,139 transmitted bytes (90.0% reduction).
Decoded-byte SHA checks matched the uncompressed representation. It did **not** become
faster over loopback: median 227.89 → 253.69 ms, headers 225.72 → 253.43 ms. Process CPU
was approximately 234 → 257 ms/request across 20 serial requests (ps CPU counters, 10 ms
resolution, not a dedicated compressor profiler). CPU includes serialization and normal
request work. Directory CPU was approximately 6.5 → 7.5 ms/request. Compression trades
CPU/header delay for bandwidth; it must not be sold as a measured office latency reduction.
The primary improvement comes from avoiding the multi-megabyte request altogether.

## Functional verification and data safeguards

| Area | Evidence / result |
|---|---|
| Registration, Foundit/paste, search, duplicate recovery | Focused Python/JS checks; actual shared registration modal saved a synthetic candidate in the restored copy; canonical read-back passed. |
| Candidate/JD attachment and concurrency | Canonical attachment/repeat rejection and two-client duplicate race; one winner; scoped membership badges matched API facts. |
| Profiles, salary, resumes, parsed JSON | Full candidate parity against legacy snapshot across linked/unlinked profiles; original resume upload/read-back and exact download bytes on synthetic records; existing parsing/security regressions. |
| Companies, contacts, placement analytics | Summaries and revisions reconciled with canonical masters; selected details, full company index after JD switches and dirty form retention verified in browser. |
| JD dashboard, details, stages/interviews/history | Existing PostgreSQL workflow/stale-update tests; selected pipeline and all candidate/round/event facts preserved by scoped projections. |
| Email, copying, recipients, attachments | Existing context/copy/recipient/offer/Gmail mock checks passed; actual contextual composer opened. No real email. |
| Onboarding / Offer Letter | Saved progress and actions verified, existing offer-version/MIME/ambiguous-send tests passed; completed-state logic unchanged. |
| Joining Date | Existing UI/date/context tests passed; missing-extension readiness guard preserved. The pending office migration was not applied. |
| Both payment registers | Existing exact-money/idempotency/concurrency tests and browser views passed. No office terms, receipts, financial transactions or statuses changed. |
| Employees | Existing employee read UI works against the restored public staff/V12 mappings; no employee or assignment mutation. |
| Polling and other employees | Second-client addition/retry/read-back; zero identical read overlap; two passive polls / zero DOM mutations over 32 seconds. |
| Desktop/mobile | Actual Candidate/Company views and JD→Overview→Back flow; private screenshots retained, console errors absent. |

The broad relevant module batch returned 202 passes initially. A pre-existing query-count
check compared a cold schema-capability probe against a warm read (16 versus 15 statements);
the identical failure reproduced on the unchanged checkpoint. Its test now warms that
existing cache before comparing cardinalities and passes. An unrelated legacy stage-clone
maintenance test lacked sealed `public`/staging fixtures in the test database and could not
run there; it is not a runtime regression or permission to rerun office migrations. The
actual restored-copy parity/mutation checks provide separate data-preservation evidence.

Further focused runs: 47 Python checks passed (scope/compression/query invariant/dashboard/
Foundit/paste), and 106 JavaScript checks passed across the selected modules. Additional
checks after the last options/read changes returned 21 Python passes; the stricter all-base-table preservation run also passed. Counts overlap;
they are not added together to inflate coverage. No full test suite was required. Existing
FastAPI/httpx deprecation and Pydantic test-fixture serializer warnings remain; no new
runtime exception was observed in final browser workflows.

The restored-copy tests fingerprint every pre-existing row in every installed V12 base
table, including manifests and tables without an `id` primary key. This includes candidate,
company, JD, membership, recruitment/resume/activity/audit/profile, proposal, payment,
onboarding and offer records. Synthetic registration/update/attachment/resume tests preserved
all captured IDs and original-field fingerprints. Original office SQL was read-only;
private configuration matched the protected backups. No SQL schema, index, migration,
advisory lock, payment calculation, OAuth/DPAPI, NSSM or NTFS policy changed.

All four approved reference HTML hashes passed, including unified V12
`a4c9a21cef040457fce8c4872d09d490962f5b98301703d7e1287fdcbf32340e`.
The generated shell's asset fingerprint changed as expected; its design/reference did not.
Approved Email Studio template/content and proposal/MoU/onboarding reference files were not
edited. Historical untracked reference files remain untouched and excluded from the commit.

## Files and purpose

- Backend read models: `desk_reads.py`, `approved.py`, `approved_router.py`, `jobs.py`,
  `candidate_registers.py` under `src/jobmitra/modules/ats_v2/` — scoped reads, canonical
  aggregates and optional compact event aliases. No schema changes.
- `src/jobmitra/core/compression.py`, `core/config.py`, `main.py`, `.env.example`,
  `.env.v12.postgres.example` — optional selective text compression, default off.
- Canonical frontend generation: `scripts/build_approved_v12.mjs`,
  `scripts/v12-lazy-workspace.mjs`, `scripts/v12-adapters/candidates.js`,
  `scripts/v12-adapters/companies.js` — entry/dependency and scoped callback wiring.
- Generated assets: `approved.mjs`, `approved-candidate.mjs`, `approved-companies.mjs`,
  `templates/v12/approved.html` — rebuilt from canonical sources; approved references immutable.
- Frontend services in `static/ats_v2/`: `approved-api.mjs`, `scoped-reads.mjs`,
  `candidate-directory.mjs`, `candidate-registers.mjs`, `candidate-registration.mjs`,
  `candidate-desk.mjs`, `parsed-resume.mjs`, `profile-navigation.mjs`, `jd-clean.mjs`,
  `jd-sync.mjs` — targeted loading, coordination, passive reads and read-back.
- `email-history.mjs`, `gmail-send.mjs`, `email-studio.mjs` — pure history extraction and
  scoped history refresh; send/security/recipient/template semantics preserved.
- `tests/scoped-reads.test.mjs`, `tests/test_scoped_desk_reads.py`,
  `tests/test_text_compression.py`, `tests/test_v12_postgres_backend.py`,
  `tests/jd-sync.test.mjs` — focused parity,
  concurrency, stale-read, private-restore and compression checks.
- This report is the necessary implementation documentation. Private screenshots, raw
  traces, dumps, ENV files and runtime reports remain outside Git.

## Remaining limits, React readiness and rollback

Native Windows has not run this branch. The office server's locality to PostgreSQL,
LAN bandwidth, actual service account, CPU and worker workload differ from this Mac.
Before approved deployment, check locked dependencies, all new routes/assets from one
revision, normal/compact ETags and 304s, compression-off default then explicitly approved
compression-on MIME behavior, office and protected remote access, Windows upload/download
paths, real duplicate prevention and unchanged historical records. Use synthetic records
and mocked Gmail; do not infer native Windows results from Mac simulations.

Remaining costs: the full legacy endpoint is still expensive for legacy operations;
selected-JD history still scales with that JD, the company summary index scales with the
company count, and the immutable monolithic component modules still incur parsing/layout
work. Direct SQL from Mac to office PostgreSQL includes many network round trips (single
read probes were about 584 ms for company summaries and 2,070 ms for one candidate scope);
these are not Windows-server-local API timings or proof of a slow PostgreSQL plan.
No speculative indexes, Redis, microservices, transaction-lock removal or React work was added.

The scoped contracts, explicit mutation invalidation and separate history projection are a
better boundary for a later incremental React pilot. A framework replacement is not needed
to obtain these measured savings, and React is not approved or implemented in this phase.

Rollback requires no database downgrade or restoration: no office schema/data writes occurred.
Keep compression false. Stop only the experimental preview if running. Use a clean separate
checkout of `pre-react-migration-2026-12-08` or the protected source ZIP for comparison/recovery;
never reset/clean a dirty working tree or restore an old database over active business data.
The existing production branch remains available at its original checkpoint. A future
approved deployment must update backend and generated assets together; an old process with
new static files is not a supported mixed revision.

Reproducible focused checks require an explicitly private restored PostgreSQL copy. The new
restored-data fixture refuses TCP/office targets and checks its dedicated database name:

```sh
export JOBMITRA_PERFORMANCE_RESTORE_SOCKET=/private/tmp/jobmitra-v12-restore-<private-id>/socket
export JOBMITRA_PG_TEST_SOCKET="$JOBMITRA_PERFORMANCE_RESTORE_SOCKET"
PYTHONPATH=src .venv/bin/pytest -q tests/test_scoped_desk_reads.py tests/test_text_compression.py
node --test tests/scoped-reads.test.mjs tests/jd-sync.test.mjs
node scripts/build_approved_v12.mjs --check
git diff --check
```

Do not point those tests at the office database. No push, merge, production ENV edit or NSSM
restart is part of this phase. Review this checkpoint and native Windows plan before activation.
