# Selection, Offer Letter and joining — 3 December 2026

> **4 December 2026 update:** The onboarding workflow supersedes the earlier automatic joining date. Selection still requires no date; joining now requires one empty Actual Joining Date input, employee entry and confirmation. Historical dates and events are preserved.

## Selection and joining

A valid date alone did not make an early selection succeed. Reproduction against
an isolated existing JD membership in Interview Round 1 returned HTTP 409:
`Selection must follow the configured hiring workflow in an active JD.` The shared
selection action called the strict next-stage outcome endpoint even for an explicit
selection before the last configured round.

The shared action now uses the existing atomic direct-movement service for an
explicit selection from an earlier stage. Ordinary final-stage selection still uses
the canonical outcome endpoint. Both preserve eligibility, active-JD, stale-stage,
workflow-version, idempotency and audit checks. Direct progression records stage
movement; it does not create interview appointments, attendance or feedback.

Selection and joining accept an omitted effective date and resolve it on the server
using the existing Asia/Kolkata office-calendar function. The UI no longer asks for
a date for these two actions. Selection records the existing `selected_at_utc` and
`selected_on` facts. Joining remains a separate action requiring actual confirmation
and records `joined_on` and `joining_confirmed_at_utc`. Existing explicit historical
dates remain supported by the canonical API, with its existing validation. Closure
and reactivation still require their existing effective dates and reasons.

Configured interview plans and Direct/no-interview plans are supported. Unknown
plans remain subject to the existing workflow-confirmation rules; no plan is
silently rewritten or interpreted as an interview having occurred. Confirmed joining
retains existing placement/billing projection and eligibility behavior; it does not
close the JD automatically or introduce payment/reminder features.

## Offer Letter

Selected by Company keeps its normal Email action (Selection Confirmation by
default) and gains an explicit Offer Letter action. The new template also appears
in the existing Email Studio dropdown. Offer Letter is an email template, not a new
recruitment stage. Existing templates, subjects, interview guidelines and configured
rounds are unchanged.

The template uses the approved renderer, logo, red details table, signature and
footer, with the requested wording and just Position and Company in OFFER DETAILS.
It makes no salary, joining-date or contractual promises. The selected document is
the authoritative offer. Missing joining dates do not block selection or offer
communication. Joined continues using the existing joining template and canonical
date.

### Attachment boundary

- One PDF or compatible passive DOCX, up to **5 MiB**.
- The file is selected locally and uploaded only in the existing Gmail review and
  send requests. Preview does not require an attachment. Sending does.
- Removal/replacement clears or replaces the draft bytes; loading races are
  invalidated. File controls are locked during review/send.
- Copy Email copies formatted text only and explicitly warns that the file was
  **not** copied. Manual sending requires separately attaching the document.
- No public download route, arbitrary server path, temporary disk file, new storage
  root or database table is introduced. Request bodies are capped at 8 MiB using
  the existing body-limit middleware; its ATS defaults remain unchanged.
- The backend validates plain filenames, strict base64, decoded size and document
  structure. PDFs reuse the existing complete/readable, unencrypted, active-content
  validation. DOCX reuses the existing bounded ZIP/XML validation and additionally
  rejects embedded objects, ActiveX and external relationships. Original bytes are
  preserved. Unsupported documents fail closed.
- Candidate/JD identifiers are bound to the attachment payload and reviewed canonical
  membership. The offer requires an unresolved Selected membership. Other templates
  cannot carry an offer attachment through this implementation.
- The recipient defaults to the canonical candidate only. Existing editable names,
  addresses, contact selection, To/Cc/Bcc and confidentiality warnings remain.
  Additional recipients require explicit employee confirmation.
- Review and durable send fingerprints bind the filename, content type, exact size
  and full SHA-256 alongside the finalized recipients, subject, content and context.
  Final confirmation displays filename, size and SHA-256. A changed attachment
  invalidates the prior review. Missing/invalid files never reach Gmail.
- One MIME message includes plain text, branded HTML/inline logo and the actual
  document bytes; it uses the existing single Gmail API submission path.
- Existing Email History records attachment metadata, not base64/document contents.
  Existing durable claims survive Gmail acceptance followed by history persistence
  failure. An unknown/accepted outcome never triggers automatic resend. Legacy
  non-attachment fingerprints keep their pre-feature representation.

### Retention and deployment limits

This is bounded transient upload handling, not an offer-document archive. Keep the
original authoritative offer securely; history retains its filename, size, type and
checksum. Reloading/replacing the composer requires selecting the file again.
No database migration or new dependency is required.

Windows DPAPI, LocalSystem, NTFS ownership/ACL policy, OAuth enrollment/scopes,
token refresh and Office LAN authorization are unchanged. No Windows service or
private ENV was changed. Native Windows attachment verification remains pending
an approved deployment. Mac simulations are not native Windows evidence.

## Focused verification

Tests use synthetic SQLite and disposable PostgreSQL schemas with mocked Gmail.
No office records or real recipients were used for mutations or delivery.

| Check | Result |
| --- | --- |
| Date-free normal final-round and direct earlier-round selection | Pass, browser/API read-back |
| Configured rounds and Direct/no-interview selection | Pass, SQLite/PostgreSQL |
| Separate explicit joining, server date and duplicate-event protection | Pass |
| Selected/default selection email without joining date | Pass, actual isolated composer and Copy Email |
| Joined/default joining email and canonical date | Pass, actual isolated composer |
| Offer action and editable template selection | Pass, existing JD → Candidate → Email workflow |
| Candidate/company/position and candidate-only initial recipient | Pass |
| PDF selection, replacement, removal and missing-file send prevention | Pass, browser |
| PDF/DOCX exact-byte MIME and content type | Pass |
| Bad path, mismatched candidate/JD, invalid/oversized/active documents | Rejected |
| Final recipient/file confirmation and confidential extra-recipient warnings | Pass |
| Final preview / copied body / generated MIME consistency | Pass |
| Existing history, attachment SHA and no stored file bytes | Pass |
| Offer sending leaves candidate Selected and does not create joining | Pass |
| Changed-file review invalidation and claim/reference conflicts | Pass |
| Acceptance then history failure, repeated/uncertain requests | One mocked send; no automatic duplicate |
| Native Windows execution / real delivery | Not performed |

Verification included 89 offer/recipient tests on disposable SQLite/PostgreSQL,
existing Gmail/Windows security regressions, focused selection/joining tests, 66
JavaScript checks, subsequent targeted checks for final renderer/legacy hash
compatibility, Ruff, syntax, whitespace and generated-source/reference validation.
Browser screenshots are private artifacts under `output/playwright/`, excluded from
Git. No real email was sent. No production migration, push or Windows deployment
was performed.
