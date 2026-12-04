# Approved selection email and Copy Formatted — 4 December 2026

The selected-stage composer previously used its older generic stage renderer.
It now lazily loads the supplied, checksum-pinned celebratory template, with escaped
canonical candidate/company/position/location substitutions. Its wording, emojis,
review link, disclaimer and responsive single-line heading are preserved. Preview,
clipboard HTML and Gmail MIME use the same rendered body. The only stylesheet
exception in Gmail validation is this exact approved responsive CSS; arbitrary
style elements remain rejected.

The reported clipboard failure was **not reproduced** in the isolated Mac browser:
the existing HTTP-compatible copy event successfully delivered HTML and plain text.
An actual browser paste retained six tables, the logo, emojis and disclaimer.
Code inspection and a deliberately denied clipboard probe did confirm that the old
failure message had no usable selection action. The fallback now focuses/selects
the finalized preview for a normal keyboard copy. Failed copy never reports success;
attachments are explicitly excluded. No browser security settings are changed.

Focused checks: 8 JavaScript cases, 2 SQLite/PostgreSQL MIME cases, generated-source,
Ruff and whitespace passed. Actual isolated composer screenshots are private local
artifacts. **Actual Gmail compose paste was verified by the user on 4 December 2026**,
who confirmed “Formatting pasted correctly” after reloading the corrected isolated
workspace. This was an unsent draft; the agent did not access the Gmail account.
No real email was sent. Native Windows/office HTTP clipboard behavior remains to
be checked after an approved deployment.

## Confirmed standalone-workspace defect

Reproduction at `/workspace-v12/email?tool=updates` with complete synthetic email
content and no selected candidate returned `Add at least one To recipient` without
even invoking the clipboard. Copy incorrectly shared Gmail recipient validation.
The copy action now validates finalized content, required fields and confidentiality
only; Gmail sending retains the full recipient check and canonical send context.
A standalone manual-copy draft never authorizes Gmail sending. An actual browser
rich paste and missing-required-field regression verify this distinction.
