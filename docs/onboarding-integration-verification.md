# Onboarding, placement, payment and email integration — 4 December 2026

Implementation is locally checkpointed on `feature/unified-workspace-v12`.
No GitHub push, Windows deployment, NSSM/private ENV change, actual office migration,
real email or office-record mutation was performed.

## Confirmed causes and corrections

- The selection composer used its older generic stage content. The exact approved
  celebratory template is now hash-pinned, lazily loaded and populated with escaped
  canonical fields, including its review link and recruitment-facilitator disclaimer.
- At `/workspace-v12/email?tool=updates`, Copy Formatted incorrectly shared Gmail's
  recipient validation. A complete manual draft with no selected candidate returned
  `Add at least one To recipient` before reaching the clipboard. Content/copy
  validation is now separate; Gmail still requires its canonical recipient review.
  Clipboard denial never reports success and offers a keyboard-selection fallback.
  The user confirmed rich paste into an unsent Gmail draft after the correction.
- Earlier automatic actual joining dates conflicted with the revised requirement.
  Joining now starts empty and requires employee entry/confirmation; selection
  remains date-free and historical/proposed dates are preserved.
- Existing manual billing milestones contained no authoritative financial receipts.
  Separate append-only candidate/company ledgers now reuse canonical confirmed
  memberships. No amounts, deadlines or receipts are inferred or seeded.
- Historical Not Joined/Cancelled memberships fell through a prototype pending-count
  default. They retain cumulative stage reach but no longer inflate awaiting action.
- Email-result refresh previously reloaded the entire workspace. It now refreshes
  the affected JD and onboarding facts; a typed joining date survives that refresh.
  Private Offer PDF history remains accessible read-only after joining or closure.

## Implementation and schema

Workflow cards retain equal 138 × 114 sizing, colors, selection outline, order and
cumulative reach while wrapping. Selected by Company provides the four-step panel,
exact fixed 13-document request, private Offer upload/history, existing MoU generation
and actual-date confirmation. Not Joined retains selection and all related history,
uses the approved reasons/Other explanation, and sends nothing automatically.

Offer PDF versions use the existing private proposal/document store. Preview,
download, replacement and removal preserve originals. Server review/send resolve the
canonical saved PDF again; exact bytes/hash enter MIME, and accepted/unknown claims
prevent silent duplicate sends. Offer/MoU messages are candidate-only. Existing
OAuth, Windows DPAPI, LocalSystem/NTFS, scope and Office LAN policies are unchanged.

Six additive tables and one balance view are described in
[onboarding-payment-migration.md](onboarding-payment-migration.md). Version 1 definition
SHA-256: `047e035ad6287fb5bfd074bda4fd409d9891285f4330280191477ddfcd2d9b57`.
No old field, table or recruitment stage was replaced. Optional-extension startup
validation accepts both reviewed pre-extension and fully migrated databases; partial
or changed extensions fail closed. New financial/Offer storage actions explicitly
require the reviewed migration. Startup never applies it.

The approved private office export was fully read/restored on the Mac. Intentional
rollback, apply and repeat passed. Counts, IDs and every original-field fingerprint
were identical across 100 pre-existing tables. Private archive and reconciliation
reports remain outside Git. Actual office migration requires separate approval and
a fresh maintenance-window backup; never reuse test credentials or the dummy app.

## Focused verification

| Check | Evidence/result |
| --- | --- |
| Selection without a joining-date input | Canonical API/JS checks passed |
| Four-step onboarding and explicit joining | Actual isolated PostgreSQL browser workflow passed; 4/4 complete |
| Fixed 13-document request | Ordered categories/applicability tests and actual composer/mock acceptance passed |
| Selection email | Actual composer and strict MIME validation passed; approved responsive CSS only |
| Copy Formatted | Standalone defect reproduced; rich clipboard paste passed; user confirmed Gmail draft paste |
| Offer PDF | Actual browser upload, preview links, saved-ID selection and mocked MIME exact-byte/SHA passed |
| Offer replacement/removal/tamper/ownership | Focused PostgreSQL/SQLite tests passed; originals retained |
| MoU | Actual approved form, mandatory review, two-page PDF, direct attachment and mocked exact-byte MIME passed |
| Not Joined | Actual dummy closure and all six reason tests passed; selection/history retained, no email |
| Payment setup, partial/full receipt | Actual browser 15,000 → 10,000 → 6,000 → 0 outstanding; grey closure |
| Separate company account | Actual browser independent amount/deadline, January 3 invoice eligibility for December 4 joining |
| Duplicate/concurrent/overpayment/correction | PostgreSQL/SQLite tests passed; protected supervisor and same-origin checks retained |
| Deadline colors | Date boundary and full-row CSS checks passed; green/grey observed in browser, unknown terms neutral |
| Pagination/search/filter | Server/API cases passed; bounded page queries and indexed placement/receipt relationships |
| Historical reach/counts | Actual browser 3 selected-reached, 0 awaiting, 2 joined after one Not Joined closure |
| Lazy loading | Actual initial JD request loaded no payment/onboarding module or selection-template asset |
| Scoped refresh | Actual mocked MoU result requested only its JD state and onboarding facts, no global snapshot |
| Dirty form retention | Entered actual joining date survived scoped email-result refresh |
| Health/startup | Both health endpoints returned 200 with PostgreSQL on the isolated app |

Final focused batch: **176 Python tests passed, 1 expected SQLite skip** for a
PostgreSQL-only caller-owned transaction rehearsal; **73 JavaScript tests passed**.
The final pending-count correction then passed **10 additional JavaScript checks**
covering direct moves and historical rounds. Ruff, Python/JS syntax, generated-source,
whitespace and original-reference checksum checks passed. The full suite was not run.
All functional writes used synthetic private PostgreSQL/SQLite fixtures; Gmail was
mocked. Warnings were existing test-client/pydantic fixture warnings, not failures.

Original approved V12, onboarding and selection reference SHA-256 values remain
byte-identical. Existing MoU/proposal clauses, fonts and Gmail private files were not
changed. Registration, employee management, resume storage and company proposal logic
were not redesigned. Existing stage/status email, readiness, recipient and uncertain-
send regressions passed; no real email was sent.

## Local screenshots

Screenshots remain private, intentionally untracked under `output/playwright/`:

- `onboarding-final-selected.png` — final selected stage/counts.
- `onboarding-complete-history-final.png` — complete read-only onboarding and Offer history.
- `approved-selection-final.png` — actual approved celebratory composer.
- `standalone-email-copy-corrected.png` — standalone copy correction.
- `onboarding-documents-approved.png` — exact document request and mocked acceptance.
- `onboarding-offer-uploaded.png` — saved private Offer PDF.
- `onboarding-mou-attached.png` — generated MoU attached directly to Email Studio.
- `candidate-payments-final.png` and `company-payments-final.png` — independent ledgers.
- `payment-tracking-mobile.png` — narrow viewport.
- `workflow-wrapped-desktop.png` and `workflow-wrapped-mobile.png` — custom-round wrapping.

## Checkpoints and deployment limits

- `cc02104` — additive schema and verified restored rehearsal.
- `4906a61` — selected onboarding and explicit joining.
- `520e61c` — approved selection email/manual fallback.
- `dbb9f17` — durable Offer PDFs and canonical attachments.
- `81db571` — confirmed standalone copy/recipient correction.
- `f42a30a` — exact-money candidate/company tracking.
- Final integration checkpoint follows this report; retrieve with `git log -1`.

Native Windows execution remains pending an approved deployment: verify existing
private document permissions, exact-byte PDF upload/download and Office HTTP copying
under the actual NSSM service. Mac simulations are not native Windows results.
The office migration, restart/cutover and any real email require separate approval.
Invoice generation/sending, tax logic and automatic reminders remain on hold.

## Changed files

- `.gitattributes`
- `Jobmitra_Onboarding_Placement_Payment_Tracking (1).html`
- `Jobmitra_Selection_Confirmation_Template (4).html`
- `docs/contractual-mou.md`
- `docs/onboarding-integration-verification.md`
- `docs/onboarding-offer-pdfs.md`
- `docs/onboarding-payment-migration.md`
- `docs/onboarding-workflow.md`
- `docs/payment-tracking.md`
- `docs/selection-email-copy.md`
- `docs/selection-offer-workflow.md`
- `scripts/build_approved_v12.mjs`
- `scripts/build_onboarding.mjs`
- `scripts/build_selection_email.mjs`
- `scripts/migrate_onboarding_payments.py`
- `scripts/v12-clean-jd.mjs`
- `scripts/v12-workspace-layout.mjs`
- `src/jobmitra/modules/ats_v2/approved_router.py`
- `src/jobmitra/modules/ats_v2/database.py`
- `src/jobmitra/modules/ats_v2/offer_documents.py`
- `src/jobmitra/modules/ats_v2/onboarding.py`
- `src/jobmitra/modules/ats_v2/onboarding_documents.json`
- `src/jobmitra/modules/ats_v2/onboarding_router.py`
- `src/jobmitra/modules/ats_v2/onboarding_store.py`
- `src/jobmitra/modules/ats_v2/onboarding_v1_postgres.sql`
- `src/jobmitra/modules/ats_v2/onboarding_v1_sqlite.sql`
- `src/jobmitra/modules/ats_v2/onboarding_v1_tables.sql`
- `src/jobmitra/modules/ats_v2/payment_router.py`
- `src/jobmitra/modules/ats_v2/payments.py`
- `src/jobmitra/modules/ats_v2/postgres.py`
- `src/jobmitra/modules/ats_v2/unified.py`
- `src/jobmitra/modules/email_studio/gmail_history.py`
- `src/jobmitra/modules/email_studio/gmail_recipients.py`
- `src/jobmitra/modules/email_studio/gmail_service.py`
- `src/jobmitra/modules/email_studio/offer_attachments.py`
- `src/jobmitra/modules/email_studio/selection_email.py`
- `src/jobmitra/static/ats_v2/approved-api.mjs`
- `src/jobmitra/static/ats_v2/approved-jd.mjs`
- `src/jobmitra/static/ats_v2/approved.mjs`
- `src/jobmitra/static/ats_v2/email-context.mjs`
- `src/jobmitra/static/ats_v2/email-recipients.mjs`
- `src/jobmitra/static/ats_v2/email-studio.mjs`
- `src/jobmitra/static/ats_v2/gmail-send.mjs`
- `src/jobmitra/static/ats_v2/jd-clean.css`
- `src/jobmitra/static/ats_v2/jd-clean.mjs`
- `src/jobmitra/static/ats_v2/offer-letter.mjs`
- `src/jobmitra/static/ats_v2/onboarding-dialog.css`
- `src/jobmitra/static/ats_v2/onboarding-documents.mjs`
- `src/jobmitra/static/ats_v2/onboarding-email.mjs`
- `src/jobmitra/static/ats_v2/onboarding-offer.mjs`
- `src/jobmitra/static/ats_v2/onboarding.css`
- `src/jobmitra/static/ats_v2/onboarding.mjs`
- `src/jobmitra/static/ats_v2/payments.css`
- `src/jobmitra/static/ats_v2/payments.mjs`
- `src/jobmitra/static/ats_v2/pipeline-email.mjs`
- `src/jobmitra/static/ats_v2/selection-email.html`
- `src/jobmitra/static/ats_v2/selection-email.mjs`
- `src/jobmitra/templates/v12/approved.html`
- `tests/direct-movement.test.mjs`
- `tests/email-workspace-copy.test.mjs`
- `tests/onboarding.test.mjs`
- `tests/payments.test.mjs`
- `tests/selection-email.test.mjs`
- `tests/selection-joining.test.mjs`
- `tests/test_gmail_recipients.py`
- `tests/test_mou.py`
- `tests/test_offer_documents.py`
- `tests/test_onboarding.py`
- `tests/test_onboarding_schema.py`
- `tests/test_payments.py`
- `tests/test_selection_email.py`
- `tests/test_selection_joining.py`
