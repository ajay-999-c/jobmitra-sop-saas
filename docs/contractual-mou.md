# Contractual MoU in Selected by Company

> **4 December 2026 update:** The onboarding workflow supersedes the earlier automatic joining date. Selection still requires no date; joining now requires one empty Actual Joining Date input, employee entry and confirmation. Historical dates and events are preserved.

This optional document workflow applies to explicitly authorized **Contract** employment
with **e-Friend Technologies**. It does not make an MoU mandatory for every selection.
The normal Offer Letter workflow remains available.

## Employee workflow

1. Open JD Tracking → Candidate Pipeline → Selected by Company.
2. Choose **Generate MoU**, between Email and Confirm joining (Offer Letter is retained).
3. Review the supplied split-panel form and live contract preview. Candidate name and
   the current office MoU date are populated; the supplied employment reference values
   remain editable and unconfirmed. The signatory designation must be supplied.
4. Use **Preview PDF** to inspect an unsaved PDF. Input changes clear the review check.
5. Confirm both employment-term review and authorization for this candidate's
   e-Friend Technologies contractual employment before finalizing.
6. **Download PDF** saves a preserved version and downloads its verified bytes.
   **Generate & Attach to Email** saves the reviewed version and opens the existing
   Email Studio with that PDF. Unchanged retries in the same form reuse the saved
   request; editing terms produces a separately preserved version.
7. Review the candidate-only recipient, email, filename and size. Sending still
   requires the existing explicit Gmail confirmation. Nothing sends automatically.

Employer, employer address, Contract employment type, Vishal Agraval's name and all
seven contractual clauses are fixed. Signatory designation is editable. Work Schedule
is one field; Probation Period accepts an integer or ordered range of 0–365 days.
Monthly CTC is an integer INR amount, with Indian grouping and words derived from
that same value. Proposed joining is a document term, never actual joining.

## Storage, authorization and compatibility

No database migration or new table is required. `MOU_GENERATED` facts in the existing
immutable `recruitment_events` store retain canonical candidate/JD/membership IDs,
review and authorization attestations, terms, template hash, version, PDF SHA-256,
size and private UUID file key. No candidate, JD, company or selection is updated.

The existing proposal document settings are reused:

```dotenv
JOBMITRA_UNIFIED_V12_PROPOSALS_ENABLED=true
JOBMITRA_UNIFIED_V12_PROPOSAL_STORAGE_ROOT=D:/JobmitraData/proposals
```

These are examples, not configuration changes performed by this implementation.
The existing Windows SYSTEM ownership/protected NTFS ACL requirements and Mac private
ownership/mode rules remain in force. MoUs use separate UUID keys in the existing
private PDF store; the fee-constrained company proposal tables are not repurposed.
No filename supplied by an employee becomes a storage path.

The same editing capability policy as Company Proposal generation applies. Office LAN
and local-development authorization retain their existing behavior; protected modes
require their existing editing capability. Contract authorization and reviewed terms
are additionally explicit per-version attestations, not a fabricated verified staff
identity or an inferred employment arrangement. No new password or capability is added.

Finalization and sending require an active JD and unresolved Selected by Company
membership. A fingerprint rejects stale candidate/JD/selection context. Historical
versions remain viewable/downloadable after progression or joining. Each read checks
canonical ownership, private filesystem safety, size and SHA-256. Failed transactions
remove only a proven-unreferenced new file; uncertain commits retain files for review.

Existing Gmail deployment, OAuth/DPAPI, LAN/remote, sender and duplicate-send restrictions
are unchanged. The `mou` template accepts a saved document ID, not a browser file upload.
Review and dispatch independently resolve and hash-check that saved PDF on the server.
Only one **To** recipient, sourced from the selected candidate's registered email, is
permitted. Additional recipients, company contacts, Cc, Bcc and manual substitutions
are rejected. Missing registered email must be corrected in Candidate Details first.
Only attachment metadata is retained in email history, never PDF/base64 contents.

Status is derived from immutable generation/email facts:

- **MoU not generated**: no saved version.
- **MoU ready to send**: latest version exists without confirmed Gmail acceptance.
- **MoU sent**: acceptance recorded for that exact candidate/JD/document ID and SHA.

Unknown outcomes and history-saving failures do not mark the document sent. Durable
claims prevent another automatic attempt, including edits to the email or allocation
of a fresh request key for the same document. An intentional resend requires the
existing separate resend confirmation. Gmail acceptance is not proof of delivery.
Generating/sending never moves the candidate, records joining, or creates an invoice.
The existing explicitly confirmed, server-dated actual joining workflow is unchanged.

## API and frontend sources

Under `/api/v12/approved/jobs/{job_id}/candidates/{candidate_id}/mou`:

| Request | Purpose |
| --- | --- |
| `GET /workspace` | Supplied-form integration |
| `GET /context` | Canonical selected membership and stale-context token |
| `POST /preview[?pdf=true]` | Read-only HTML/PDF draft; no event or physical file |
| `POST` | Reviewed, authorized, idempotent final generation |
| `GET` | Preserved version/status history |
| `GET /{document_id}/pdf[?download=true]` | Ownership/hash-verified view/download |

POST routes retain same-origin and UUID idempotency-header checks. Final generation
also requires the matching request-body key. Existing `/api/v12/gmail/review` and
`/send` handle the same finalized HTML and saved attachment; no parallel send API exists.

Immutable user references:

- `Jobmitra_MoU_Fillable_Template.html`: `fbf60920c868a508930f7fc3e538471a8171a45a189fe449961413f323132636`
- `Jobmitra_MoU_PDF_Template.html`: `1f6ff7b74d00afbad4730a2f061816175203e74aa0cc8d28cb2e5d92ad9dd506`

`scripts/build_mou.mjs` checks these hashes and produces the integrated form, CSS and
verbatim server template. The normal V12 build/check invokes it. The PDF renderer
uses strict, autoescaped Jinja from the supplied template and translates its known
structure into the existing ReportLab engine. It reuses the tracked OFL font assets
(including the rupee glyph) and the supplied embedded logo. No runtime browser,
external fetch, new PDF dependency or duplicated contractual prose is required.
Template validation normalizes CRLF to LF but rejects actual content modifications.

## Focused verification — 3 December 2026

- 148 Python checks passed across synthetic SQLite and private Unix-socket PostgreSQL
  schemas; final operator-policy route checks were rechecked on both backends.
- 63 JavaScript checks passed, including existing Offer Letter, interview readiness,
  recipient, template-context and unreadable-response behavior.
- ReportLab output: all supplied clauses/paragraphs, corporate address, fixed name,
  rupee amount/words, two-page reference layout and signature block verified.
- Generation retries/concurrency, stale selection, cross-candidate/JD ownership,
  hash corruption, failed-insert cleanup, mandatory confirmation, protected access,
  same-origin rejection and LF/CRLF/content-change validation checked.
- Desktop 1500×1000 and mobile 390×844 actual browser workflow verified with isolated
  dummy data: preview, reviewed final download, automatic Email Studio attachment,
  Copy Email, one mocked acceptance, status update and historical download.
- Browser download, MIME attachment and stored document SHA/bytes matched exactly.
  Candidate remained `SELECTED / PENDING_JOINING`, actual joining date null.
- Intentional new versions preserve earlier PDFs; an accepted send followed by a
  history-save failure cannot cause an automatic duplicate send.
- Ruff, syntax, generated-source checks and Git whitespace checks passed.

Browser evidence is retained privately under `output/playwright/mou-*`; test database,
PDFs and mock MIME are under ignored `runtime/mou-check`, not Git. No real email was
sent, no office database or private ENV was changed, and no migration was run there.
Native Windows execution remains unverified; existing secure Windows storage code
was reused without alteration. Push, production restart and deployment require approval.
