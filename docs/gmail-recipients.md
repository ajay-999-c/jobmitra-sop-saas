# Reviewed Gmail recipients and selected-JD context

> For `jobs@jobmitra.com` on `feature/gmail-inbox`, follow [shared Gmail activation](gmail-inbox/oauth.md). It supersedes the historical account and send-only instructions below.

The integrated candidate Email Studio supports up to 50 draft recipients in one
Gmail MIME message and one `users.messages.send` call. The existing `gmail.send`
scope, Mac loopback profile and Windows Office LAN authorization are unchanged.
No credential re-enrollment, environment changes or database migration is needed.

## Draft controls

The recipient section lists editable names, addresses and To/Cc/Bcc types. Add
Candidate uses the selected candidate; Add Contact Person lists active contacts
from the explicitly selected JD's company; Add Recipient creates a manual row.
Remove deletes only a draft recipient. None of these actions writes to candidate
or company master records. Invalid addresses, duplicates across all three types,
and a missing To recipient block sending and copying.

Candidate templates start with the registered candidate only. Company submission
and company F2F templates start with the JD company contact only. Switching to a
new template does not carry added recipients into it; returning to an already
edited template restores that template's draft list. The Not Selected shortcut
uses the same context refresh and recipient reset as the template selector.

Company interviews can explicitly include the candidate and multiple company
contacts. Additional recipients are never silently added to rejection, screening,
offer, joining or company-facing communications. The complete send confirmation
lists every To/Cc/Bcc recipient and any applicable privacy, visibility and manual
address warnings. Manual addresses are syntax-validated but **not mailbox-identity
verified**. The employee must explicitly acknowledge authorization and privacy.
Office LAN access remains shared network authorization, not verified employee
identity; recruiter assignment does not grant send authorization.

## Canonical context and review

`GET /api/v12/gmail/draft-context/{candidate_id}?job_id=...` returns a read-only
snapshot of the selected candidate, explicit JD membership, company and active
contacts. It never chooses another or the most recent candidate JD. Requests with
no JD remain candidate-only drafts and cannot claim company contacts.

`POST /api/v12/gmail/review` validates every recipient against that snapshot:

- `candidate` addresses must match the registered candidate.
- `company_contact` IDs and addresses must belong to that JD's company.
- `manual` recipients cannot claim a canonical contact ID and require explicit
  warning acknowledgment before sending.

Names may be edited for this draft without changing master records. Any changed
canonical candidate/JD/company/contact snapshot requires reopening the draft.
Review is read-only and creates no send claim. Its digest binds recipients, types,
context fields, template, subject, HTML and plain text. `/send` independently
revalidates the same facts and refuses stale reviews or unacknowledged warnings.
Test mode still permits only the approved Pooja sample address and approved test
JD IDs; it cannot add or redirect recipients.

The selected template is passed to the existing `/api/v12/email-context` resolver.
Company-referencing templates load the company linked to the explicit JD even
when the candidate is at an earlier stage. Confidential templates retain company
redaction. Canonical values cannot silently be replaced by unrelated company or
JD values. Genuinely missing required context can be supplied for this draft and
is highlighted during review. Required bracketed placeholders block sending.
Copy and Send both validate and use the same rendered preview. Context changes
block both actions while loading; obsolete iframe loads and late context responses
cannot replace the newer draft.

## History and uncertain outcomes

Stage-aware interview drafts additionally retain an allowlisted communication
record and canonical context proof. See [interview email enhancements](interview-email-enhancements.md)
for attendance, historical-round selection and schedule validation rules.

The existing immutable recruitment-event JSON stores the complete finalized
recipient list, types, context, warnings, reference, status, timestamp and Gmail
message/thread IDs. No new table or column is needed. Existing single-recipient
history remains readable and its fingerprints remain compatible.

A short transaction commits the durable claim before Gmail I/O. Recipient order
or identity annotations alone cannot authorize a duplicate of the same message.
One recipient list produces one transport call. If Gmail accepts but result
persistence fails, the durable claim remains Sending and eventually displays an
unknown outcome. Neither the backend nor the frontend automatically repeats it.
An intentional resend still requires the existing separate confirmation and
parent reference. A non-JSON response retains the existing uncertain-send guard.

## Verification and preserved boundaries

Focused tests use synthetic SQLite and a private Unix-socket-only PostgreSQL
instance with mocked Gmail. Browser verification uses a separate synthetic
preview whose transport writes MIME to a local fixture instead of contacting
Gmail. The preview, copied text, MIME HTML/plain content and finalized headers are
compared; invalid/duplicate rows, recipient editing/removal, privacy resets,
company mapping and history are exercised. No real email or office record is used.

Approved HTML/template text and branding, Windows DPAPI/LocalSystem/NTFS checks,
OAuth enrollment, token refresh, send-only scope, same-origin rules and Office LAN
checks are preserved. Native Windows verification is still required after a
reviewed deployment; Mac mocks do not establish native Windows results.

Existing independent drafts without a canonical candidate, multi-candidate
submission batches and proposal-attachment workflows retain their prior manual
copy behavior. This enhancement adds multiple recipients to a single canonical
candidate/JD draft; it does not introduce bulk candidate sends or attachments.

## Implementation files

- Context API: `src/jobmitra/modules/ats_v2/unified.py`, `unified_router.py`.
- Gmail API, MIME, review and history: `src/jobmitra/modules/email_studio/gmail_router.py`,
  `gmail_service.py`, `gmail_history.py`, `gmail_recipients.py`.
- Composer adapters: `src/jobmitra/static/ats_v2/email-studio.mjs`,
  `email-context.mjs`, `email-recipients.mjs`, `gmail-send.mjs`, `pipeline-email.mjs`.
- Focused regression tests: `tests/test_gmail_recipients.py`, `test_gmail_live.py`,
  `test_gmail_phase1.py`, `email-recipients.test.mjs`, `gmail-response.test.mjs`,
  `email-workspace-copy.test.mjs`.
- Runbooks: this document, `docs/gmail-phase1.md`, `docs/gmail-windows.md`.

The approved-source generator check passes without changing generated components:
these integrations are existing external modules, and the approved reference HTML
retains SHA-256 `a4c9a21cef040457fce8c4872d09d490962f5b98301703d7e1287fdcbf32340e`.
