# Email Studio integration audit — 1 December 2026

The audit followed JD Tracking → configured interview stage → candidate Email in
the running Mac application at port 8000, backed by the office PostgreSQL schema.
Office API mutations and Gmail sends were blocked in the inspection browser.
Separate synthetic records and a mocked Gmail transport were used for write tests.

## Requirement status

| Requirement | Before correction | Verified result |
| --- | --- | --- |
| Professional email headings | Partially implemented | Implemented and visible; screening heading completed, dynamic interview and existing outcome headings retained |
| Subtitles and introductory paragraphs | Partially implemented | Implemented and visible; screening subtitle and repetitive pending-interview introduction corrected |
| Additional meaningful sentences where needed | Partially implemented | Implemented and visible; screening follow-up and joining guidance completed; already substantive content retained |
| Dynamic standard/custom round headings | Implemented and visible | Actual configured round name; confirmed schedules use “Your {round} is Scheduled” |
| Stage/status-aware automatic selection | Implemented and visible | Backend facts distinguish pending, scheduled, rescheduled, completed, rejected, selected and joined |
| Completed historical round email | Implemented and visible, conditional on evidence | Selected historical round retained; confirmed attendance uses completion wording; movement alone stays neutral |
| Editable multiple recipients | Implemented but not visible when Gmail unavailable | Implemented and visible independently of Gmail availability |
| Add Contact Person | Implemented but not visible when Gmail unavailable | Implemented and visible; linked company contacts, draft-only selection |
| To, Cc and Bcc | Implemented but not visible when Gmail unavailable | Implemented and visible; duplicate and invalid addresses still rejected |
| Canonical company/JD context | Implemented and visible | Explicit JD membership, company and round IDs retained; stale context blocked |
| Optional Interviewer Name/Position | Implemented and visible | Editable; blank rows omitted; contact never automatically assumed to be interviewer |
| Sequential default round names | Implemented and visible | Unsaved +1 produced the next number; saved/custom historical names remain unchanged |
| Internal-only Short Description | Implemented and visible in round editor | Existing persistence and email allowlist retained; never part of external interview context |
| Exact readiness guidelines | Implemented and visible after selecting Online | Exact wording, correct placement; omitted for phone/in-person and completion/outcome emails |

“Visible” applies to the relevant template and workflow. Optional interview fields
are intentionally absent from outcome templates. Completion wording must not imply
attendance without evidence or explicit employee confirmation. Flexible/unspecified
mode does not mean Online.

## Confirmed causes

1. `bindGmailSend` created the recipient editor only after Gmail status returned
   `enabled=true`. The running Mac uses Office LAN policy with the Mac-loopback
   Gmail deployment profile, so Gmail correctly reports its existing configuration
   restriction. This unnecessarily hid **draft** controls as well as disabling send.
2. The interview renderer is already integrated into the live JD workflow. The
   inspected pending round had no confirmed schedule, so a scheduling-update
   heading was correct. Selecting Online immediately showed the exact guidelines.
3. Content improvements were incomplete for short screening/joining follow-ups.
   Most other templates already had substantive approved content; those were retained.
4. The actual JD action loads the embedded approved composer, patched by
   `email-context.mjs` and `interview-email.mjs`, through `email-studio.mjs`.
   It does not load the standalone legacy `/email/updates` document. No stale asset
   or wrong renderer was found in this workflow.

## Correction and security boundary

`GET /api/v12/email-draft-context/{candidate_id}?job_id=...` reuses the existing
canonical recipient snapshot under the normal workspace read boundary. It does
not load OAuth credentials, refresh a token, write records or authorize sending.
The existing Gmail draft-context route remains available for compatibility.
Gmail review/send retain deployment authorization, same-origin protection,
recipient/context validation, explicit confirmation and durable duplicate claims.

The recipient editor now loads independently of Gmail status, including when
Gmail is disabled, misconfigured or returns a non-JSON error. Send remains disabled
in those cases. A standalone manual draft permits manual recipient entry without
acquiring sending rights. Stale canonical identities still block editor installation
and sending. No production/private configuration or Gmail security rule was changed.

Content changes use the same approved table renderer. No subjects, original HTML,
CSS, logo, signature, footer, recipient mapping or recruitment decisions were changed.

| Template | Before | After |
| --- | --- | --- |
| Screening invitation heading/subtitle | Your screening with Jobmitra / A step towards exploring your next opportunity. | Your Jobmitra Screening Invitation / Please review the screening details and share your availability. |
| Screening completed | Review and no-progression-decision explanation only | Retains it and asks for changed availability/contact details |
| Joined | Existing congratulations and growth wishes | Retains them and directs onboarding/employment questions to employer HR |
| Pending candidate interview introduction | “for {candidate}, for the {role}” | “We are coordinating your {round} for the {role} position at {company}.” |

## Verification evidence

- 88 focused JavaScript checks: integrated rendering, exact guidelines, stage
  context, recipient defaults/validation, disabled/unavailable Gmail, stale drafts,
  non-JSON send failures, uncertain outcomes and mocked MIME consistency.
- 12 additional JavaScript checks: rich copy, subject behavior, round naming and
  live-recipient confirmation behavior.
- 88 Python tests passed across disposable SQLite and PostgreSQL schemas:
  canonical recipients, authorization, multi-recipient MIME/history, durable
  duplicate claims, historical round/status and attendance validation.
- 44 additional Python tests passed for Gmail/Windows security and live-send
  regressions; 17 tests skipped without their optional native/disposable fixtures.
  These are Mac results, not native Windows execution.
- Ruff, Python/JavaScript syntax, whitespace and approved generated-source checks.
- Browser: five standard/custom rounds, Google Meet, Flexible/unspecified → Online
  without reopening, in-person/telephone exclusions and custom rescheduling.
- Browser: editable To/Cc/Bcc, linked contact selection, optional interviewer rows,
  shared greeting, Bcc exclusion from body, Copy Email and HTML download.
- One **mocked** send through the isolated application's actual review/send APIs;
  a single mock transport call, exact preview/MIME content, selected round and
  finalized recipient/communication read-back from isolated history.
- Historical completed round: neutral direct-move wording; explicit dummy-record
  attendance confirmation renders the approved completion message and no upcoming
  schedule/readiness details. No actual office attendance was asserted.

Screenshots are private verification artifacts under `output/playwright/`, excluded
from commits. Native Windows re-verification and actual Gmail delivery are outside
this audit. No real email was sent, no migration was run, and the office backend
was never replaced with the synthetic dataset.
