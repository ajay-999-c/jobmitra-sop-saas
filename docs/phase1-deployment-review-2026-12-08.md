# Phase 1 final review — 8 December 2026

Reviewed all 37 paths in `74926be695feab76542b55ca9c06788c99434c1a` on
`feature/performance-optimization`, against protected baseline
`73cfa17993efb0fe2e1000be126e574bcf361dda`. The original performance report remains
historical evidence; the corrections and final checks below supersede its two
outstanding test qualifications. Production activation remains unapproved.

## Findings and corrections before the GitHub checkpoint

1. Parsed-resume draft creation, PDF extraction and approval loaded canonical data
   but did not notify the mounted profile. The review panel/version list remained
   stale after a successful save. Candidate-only email-history refresh had the same
   missing notification. Added opt-in, candidate-addressed publication, preserving
   ordinary profile loading without extra repaint or a full-workspace request.
   A completion for another candidate does not repaint the active profile.
2. A loaded JD's older membership projection always replaced newer candidate-scoped
   membership in JD Pools. Added request-order and mutation-epoch checks across
   directory/profile/JD projections, including membership removal. A late directory
   cannot paint obsolete rows after a newer scope; it retries. Resume register and
   company detail publication retain newer scoped data. Identical reads remain
   deduplicated and no persistent browser cache is introduced.
3. Lazy generated component assets lacked LF checkout rules. Added narrow LF rules
   for generated `approved-*.mjs` and the three generated workspace stylesheets.
   Git's `core.autocrlf=true` filters preserve LF on all seven affected outputs.
   This is a Mac-hosted Git conversion check, not a native Windows test.

No approved HTML/email template, schema, business-rule validation, authorization,
OAuth, document-security implementation or production configuration was changed.
Canonical generator and generated assets are updated together.

Local correction checkpoints: `cca279c` (scoped refresh) and `c35b42f` (Windows LF rules).

## Scope and compatibility review

| Reviewed paths from the 37-file checkpoint | Result |
| --- | --- |
| `.env.example`, `.env.v12.postgres.example`, `core/config.py`, `main.py`, `core/compression.py` | Opt-in compression remains false; security and binary/credential exclusions preserved. No dependency added. |
| `approved.py`, `approved_router.py`, `desk_reads.py`, `jobs.py`, `candidate_registers.py` | Parameterized scoped reads, canonical IDs, complete selected-candidate history/rounds; dashboard metrics remain global. Existing default legacy response remains available. |
| `build_approved_v12.mjs`, both changed adapters, `v12-lazy-workspace.mjs` | Ordinary Candidate/Company entry avoids full state; explicit detail/skill/resume reads. Single visible-workspace synchronizer and guarded dirty form paths. |
| Generated `approved.mjs`, `approved-candidate.mjs`, `approved-companies.mjs`, `templates/v12/approved.html` | Byte-for-byte generator check passes. Immutable references unchanged. Other generated component outputs verified too. |
| `approved-api.mjs`, `scoped-reads.mjs`, `candidate-directory.mjs`, `candidate-registers.mjs`, `jd-sync.mjs` | Deduplication, mutation invalidation, stale response rejection, scope precedence, passive unchanged reads; corrected findings above. |
| `candidate-desk.mjs`, `candidate-registration.mjs`, `parsed-resume.mjs`, `profile-navigation.mjs`, `jd-clean.mjs` | Registration/profile/resume/read-back and JD return context retained; parsed review notification corrected. |
| `email-history.mjs`, `gmail-send.mjs`, `email-studio.mjs` | History extraction remains pure, original exports retained; no sending/auth/template changes. Candidate-scoped history notification corrected. |
| Five checkpoint test files and implementation report | Relevant assertions reviewed; sealed restore test resolved; cold/warm query invariant strengthened. |

New scoped contracts use the existing approved-router access boundary and return
private no-store data. `/api/v12/approved/state` retains its default contract;
`/jobs/{id}/state` defaults to the original event aliases. `compact=true` explicitly
removes duplicate wire aliases while retaining before/after/payload facts, and the
client accepts both aliases. Candidate state returns that candidate's complete
resumes/events/activities/placements and the complete configured round definitions
for associated JDs, without replacing another JD's full pipeline. Company summaries
are an intentional complete small directory index, not a paginated master/history
snapshot; address/contact editing fetches the canonical company and its revision.

## Fresh final verification

- **80 focused JavaScript checks passed**, covering scoped reads, cross-scope order,
  post-fetch invalidation, deduplication, candidate directory, JD synchronizer,
  profile/Back navigation, pipeline email/context, copy behavior and mocked Gmail
  recipient/ambiguous-send guards. No real email.
- **23 focused Python checks passed** against the explicitly private Mac restore:
  five scoped parity/global metrics/history/data-preservation checks, compression
  semantics, cold/warm query invariant and PostgreSQL readiness.
- **1 sealed-stage clone test passed** using the sealed schema/public fixtures from
  the verified complete backup in a separate socket-only PostgreSQL 18 instance.
  The prior unavailable fixture is resolved; original office data was not used as
  a writable test target.
- The query invariant now records SQL plus parameters for cold small/large and warm
  small/large datasets. Each pair is identical. The sole cold-only statement checks
  `information_schema.tables` for `jd_workspace_versions`. Thus warmup does not hide
  candidate-count-dependent queries.
- Actual Chromium Candidate Desk on a Gmail-disabled, compression-disabled private
  PostgreSQL restore: synthetic original resume + JSON draft saved through the
  actual UI; review fields immediately visible; explicit approval immediately
  displayed two preserved versions, APPROVED_FIELDS, saved skill and title.
  No `/api/v12/approved/state` request occurred. This specifically verifies the
  corrected rendered workflow rather than a standalone projection test.
- Generator `--check`, changed Python Ruff/syntax, changed module Node syntax,
  Git whitespace and Git LF conversion checks passed. Existing FastAPI/httpx
  deprecation warning remains. No full suite rerun was needed.

The previous report's broader focused runs and performance samples are reused as
accepted Mac evidence. Counts overlap; they are not added together. No new native
performance claim is made from the corrective browser check.

## Immutable recovery evidence

Verified complete PostgreSQL archive:

`/Users/mac/Library/Application Support/Jobmitra/Backups/PostgreSQL/pre-react-20261208T074245Z/jobmitra_dev-complete.dump`

SHA-256: `cea7ed46c2c2b9849ae12b1c37e7c2eeed46c10ce33faa74330998842fe36d3e`.
It restored completely into a fresh private PostgreSQL 18 cluster with TCP disabled;
the sealed fixture and restored business-row parity checks passed there.

Protected source ZIP:

`/Users/mac/Library/Application Support/Jobmitra/Backups/Application/pre-react-2026-12-08/Jobmitra_Pre_React_Backup_2026-12-08.zip`

SHA-256: `e9cf5ce64cc1a441cc827510e87f4b0b6902513d0d00518d0d82326644ad5941`.
SHA and ZIP CRC checks pass. Four approved reference HTML SHA values match the prior
report, including primary V12 `a4c9a21cef040457fce8c4872d09d490962f5b98301703d7e1287fdcbf32340e`.
Both private Mac ENV files still equal their protected pre-React backup copies.

Production branch remains `73cfa17993efb0fe2e1000be126e574bcf361dda`.
The protected annotated tag object remains
`a4c466cf2eb4c8a54baecdc3a39ef01366247c5a`, resolving to that same baseline.
Private restored data, browser evidence, dumps, ENV, documents and historical
untracked references are excluded from the Git checkpoint.

## Windows readiness decision

**Ready for a reviewed isolated Windows preview; not yet approved for production.**
No Windows direct session exists. Current NSSM/deployed revision, native performance,
Windows document/OAuth backup recovery, LocalSystem ACL/DPAPI read/refresh behavior,
Windows upload/download and multi-employee checks remain gates. They are not
reported as passed based on Mac simulation. Keep compression false.

Use [the Windows runbook](phase1-windows-deployment-readiness.md) for the exact
read-only inventory, backup/restore commands, isolated preview, native acceptance
matrix, Windows Codex instructions, separately approved activation, and atomic
code/generated-asset rollback. Do not stop the office service or update its live
checkout during this preparation. Do not run migrations/backfill or apply the
pending Joining Date migration. No React, office write, live email, production
ENV/NSSM/ACL change or database rollback is part of this review.
