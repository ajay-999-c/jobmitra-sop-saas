# Candidate and Company Payment Tracking

Both central views sit directly below JD Dashboard and load only on access. Each
confirmed JD membership is the canonical placement; candidate/company accounts are
separate. Existing placements appear with **Amount / terms not confirmed** until an
employee explicitly sets the payable amount and terms. No fee, historical receipt
or contractual due date is inferred. Existing Placement & Billing manual milestones
remain accessible as historical notes and are not converted into financial receipts.

Amounts are decimal text at input and integer paise in storage/JSON; the browser
uses BigInt formatting. The list uses server search, status filters and pagination.
Company invoice eligibility is joining +30 calendar days; it is never a payment due
date. Invoice generation, taxes, email reminders and background schedulers remain off.

Receipts append amount, date, mode, optional reference/note, recording time and the
available authorization actor context. Shared LAN authorization does not identify
an employee. Corrections append an exact linked reversal and reason; they require
the existing supervisor policy (Office LAN/local development retain their approved
shared policy). Original receipts and terms revisions cannot be edited or deleted.

Short serialized write transactions, per-obligation PostgreSQL locks and database
constraints protect balances. Request-key replay, stale terms revisions, duplicate
transaction-reference checks, positive exact amounts, date limits and overpayment
checks prevent duplicate/lost receipts. A changed agreement creates another terms
revision, with a reason, and cannot reduce the payable amount below received money.

Rows: green outstanding/not due; yellow due within seven days or today; red overdue
with positive balance; grey paid in full/closed. Unconfirmed amount/deadline is
neutral, never overdue. Partial payments retain their deadline color. A reversal can
reopen the financial balance with an audit record; neither closure nor reversal
changes the JD, candidate stage or recruitment history.

APIs under `/api/v12/approved/payments`:

- `GET /{CANDIDATE|COMPANY}` — search/status/page/page_size, optional job_id.
- `POST /{payer}/placements/{membership_id}/terms` — confirmed setup/revision.
- `GET /obligations/{uuid}/history` — original receipts and all terms revisions.
- `POST /obligations/{uuid}/receipts` — confirmed received amount.
- `POST /obligations/{uuid}/transactions/{uuid}/reverse` — reasoned reversal.

Mutation bodies require UUID idempotency keys matching their header; same-origin,
authorization and canonical ownership checks remain effective. APIs fail with the
reviewed migration requirement when the optional extension is absent. No startup
migration occurs. See onboarding-payment-migration.md for separately gated backup,
restored rehearsal and production procedures. No office migration has been applied.

Verification: 16 focused Python cases cover SQLite/PostgreSQL, actual HTTP page-size
parsing, protected mode, same-origin and supervisor boundaries; 2 JavaScript checks
cover exact display and lazy loading. Actual browser setup/receipts show 15,000 less
5,000 less 4,000 leaving 6,000, then full closure; the independent company account
has 25,000 outstanding, a contractual December 15 due date and January 3 invoice
eligibility. All records are synthetic. Original office data remains unchanged.
