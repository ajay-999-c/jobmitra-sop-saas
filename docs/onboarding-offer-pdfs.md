# Durable Offer Letter PDFs

The onboarding Offer Letter option saves an existing PDF (up to 5 MiB) in the same
private, immutable cross-platform store used for Company Proposals and MoUs. It
uses UUID storage names, canonical membership ownership, strict PDF validation and
size/SHA verification on every read. No Offer Letter generation is introduced.

Each replacement creates a version. Removal appends an audit action and removes
only the active draft reference: original bytes and historical previews/downloads
remain. Replaced/removed versions cannot be sent as the current offer. A document
referenced by any email attempt cannot be removed; upload a new version instead.

Email Studio receives only the saved document ID. Review and send independently
resolve its authorized membership, exact bytes and hash. The immutable PDF identity
is included in recipient/content review and durable claims. A fresh reference or
edited subject cannot silently resend the same document. Existing explicit resend
confirmation remains required after acceptance or uncertainty. Sent status requires
confirmed Gmail acceptance, not merely generation or a network attempt.

Offer and MoU email recipients are restricted to the candidate's registered address;
no company contacts, Cc/Bcc or manual redirection. Other templates retain multi-
recipient editing. MoU generation still uses the existing approved form and PDF,
without download/re-upload. Neither document workflow changes recruitment stages.

Requires the separately reviewed onboarding/payment extension; application startup
never migrates the office database. Existing transient offer API remains compatible.
No new private-storage setting, security policy or Gmail credential change is needed.

Verification uses synthetic PostgreSQL/SQLite and mocked Gmail, including original
PDF bytes in MIME, replay, replacement/removal, cross-membership and recipient
rejection, history, hash failure and existing MoU tests. Actual browser upload and
canonical Email Studio attachment selection passed. Native Windows remains pending
an approved deployment. No real email or office-record mutation was performed.
