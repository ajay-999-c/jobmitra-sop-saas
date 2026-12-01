# Interview configuration and stage-aware email

## Scope and causes

The existing multi-recipient implementation is reused. One canonical candidate/JD
draft still creates one MIME message and one Gmail submission, with editable To,
Cc and Bcc recipients, authorization warnings and a durable send claim. See
[recipient and history safeguards](gmail-recipients.md).

Previously, selecting a round generally selected an invitation regardless of its
status. Pipeline progression was treated as round completion without separating
actual attendance. Schedule fields were not consistently hydrated from the
selected round's activity, and the existing generic round renderer did not cover
the confirmed mode, optional interviewer or shared audience consistently.

The canonical resolver now uses the explicit JD membership and selected stable
round ID, recruitment events and matching interview activities. It does not use
card colors or infer the JD from a candidate's most recent application. Existing
async context-loading guards and confidential-template company redaction remain.

## Selection and attendance rules

| Selected context | Default draft |
| --- | --- |
| Pool, Contact or Screening | Existing screening communication |
| Company Submission | Existing company candidate-submission communication |
| Round awaiting action, no complete confirmed schedule | Pending scheduling update; invitation sending blocked |
| Round with confirmed date, time, mode and required venue/link/ID | Scheduled interview |
| Revised schedule | Rescheduled interview |
| Completed interview with confirmed attendance | Interview completion and follow-up |
| Progression beyond a round without attendance evidence | Neutral recruitment-stage update |
| Rejected at the selected round | Existing application status update |
| Selected or Joined | Existing selection or joining communication |

Historical round actions retain that round even after progression to another
round. A scheduled activity alone is not attendance evidence. Completion requires
a DONE interview activity with explicit attendance confirmation and a past
occurrence, or an explicit employee attendance declaration in the email workflow.
The declaration is recorded with the durable email claim; it does not alter a
pipeline stage or pretend that Office LAN attribution is verified employee identity.

The template dropdown remains editable. All standard and custom round names use
the configured name and stable ID. Preparing, copying or sending never advances
the recruitment pipeline. No stage update automatically sends email.

## Content comparison

| Template | Previous behavior/content | Updated behavior/content |
| --- | --- | --- |
| Custom, technical and final interview invitations | Generic or fixed-round headings; schedule could be implied | `Your {round} is Scheduled`, confirmed dynamic details, relevant mode instructions |
| Pending interview | Invitation could imply a confirmed schedule | `{round} Scheduling Update`; visible missing-field notice stays in the editor |
| Rescheduled interview | Generic invitation wording | `Your {round} has been Rescheduled`, revised details |
| Completed round | Generic follow-up or invitation could be selected | `Your {round} is Complete` only with confirmed attendance; neutral status wording otherwise |
| Company candidate submission | Job-title-only main heading | `Candidate Profiles for Your Review`, with the requested next action |
| Shared/company interview | Candidate-exclusive greeting and wording | Contact greeting or `Dear all`, neutral candidate/round wording |

Confirmed candidate-only completion uses the requested thank-you subtitle and
body, with the existing red `INTERVIEW STATUS` table containing Position, Hiring
Company, Interview Round and Completed. Completion omits dates, meeting links,
interviewer details, readiness instructions and stale personal notes. Internal
feedback and round descriptions never enter external context.

The other existing templates were reviewed: screening, cleared-round follow-ups,
selection, rejection, offer and joining retain their approved purpose-specific
content. Candidate Contact and Job Description references reuse existing options;
this change does not create additional templates. The approved signature, footer,
logo, red table renderer and split-panel layout remain in use.

Optional interviewer name and position render only when supplied. Choosing a
company contact as interviewer requires an explicit selection. Online messages
show confirmed meeting details; recognized Google Meet, Zoom and Teams URLs also
show the platform. In-person messages show venue and existing travel guidance;
telephone messages show calling instructions without video guidance. An incomplete
draft may be previewed, but copying/sending an invitation requires validation and
explicit schedule confirmation.

## Persistence and internal-only data

No migration is needed:

- Internal short descriptions use a dedicated `ROUND_INTERNAL_DETAILS_UPDATED`
  configuration event with a stable-round-ID map. Reorder/rename and old clients
  preserve descriptions; explicit clearing is supported. Both workflow and bulk
  workspace reads hydrate it. PostgreSQL workspace loading stays at three queries.
- Interviewer and scheduling fields use existing interview activity JSON.
- Final recipients and typed communication context use existing immutable email
  event JSON, including the selected stage, round, intent and attendance declaration.

Default names are sequential `Interview Round N`. Add/preset operations preserve
saved/custom names, retired names, stable IDs and historical order. Descriptions
appear in the compact editor and workflow hover text, without larger cards.
An explicit email allowlist excludes descriptions, internal notes and feedback.

Copy, preview and Gmail use the same rendered message. Backend review binds the
final recipients, content and selected communication context. Stale canonical
facts require reopening the draft. Legacy single-recipient fingerprints remain
compatible. Gmail acceptance followed by history failure retains the durable
claim and unknown-outcome guard; automatic resend remains prohibited.

## Verification

Focused tests cover synthetic SQLite and private Unix-socket PostgreSQL data,
mocked Gmail acceptance/failure, round persistence and query budget, pending,
scheduled, rescheduled, attended, direct moves, rejection, selection and joining.
They also exercise optional interviewer combinations, standard/custom round
names, multiple JD contexts, recipient privacy and duplicate-send safeguards.

Desktop/mobile browser checks use a separate synthetic preview whose Gmail
transport writes MIME to a local fixture. They cover round description save and
reopen, reorder and naming, template defaults, manual template/subject controls,
mode-specific fields, shared recipients, Copy Subject and Copy Email. One mock
send was compared byte-for-byte with preview HTML/plain content (normalizing
transport line endings and the existing inline logo CID replacement). History
retained the selected historical round. Before/after snapshots of candidate,
company, JD, round, membership and activity tables were identical.

No live email, office migration or office business-record write was performed.
Native Windows browser/service verification remains required after an approved
deployment. Mac-based Windows security mocks do not establish native results.
DPAPI, LocalSystem/NTFS checks, OAuth scope/enrollment/refresh, UTF-8 reads,
non-JSON response handling, Office LAN access policy and NSSM settings are unchanged.
The immutable approved reference retains SHA-256
`a4c9a21cef040457fce8c4872d09d490962f5b98301703d7e1287fdcbf32340e`.

Independent drafts without canonical membership and multi-candidate submissions
retain their existing manual-copy limitations. No attachments or bulk candidate
sends are added. Attendance declarations depend on the authorized employee's
confirmation; the application cannot independently prove attendance.

## Source map

- Round configuration: `ats_v2/schemas.py`, `jobs.py`, `scripts/v12-adapters/jobs.js`,
  `scripts/v12-clean-jd.mjs`, `scripts/build_approved_v12.mjs`, generated approved assets.
- Canonical status and review: `ats_v2/interview_context.py`, `unified.py`,
  `email_studio/gmail_history.py`, `gmail_recipients.py`, `gmail_service.py`.
- Composer adapters: `interview-controls.mjs`, `interview-email.mjs`,
  `email-context.mjs`, `email-studio.mjs`, `pipeline-email.mjs`, `gmail-send.mjs`.
- Focused additions: `test_round_configuration.py`, `test_interview_email_status.py`,
  `round-naming.test.mjs`, `interview-email.test.mjs`, plus existing email regressions.

## December 1, 2026 — Interview Readiness Guidelines restoration

The approved online checklist text was still present, but the dynamic formatter
cleared it and restored it only when schedule confirmation was checked. Online
scheduling drafts therefore omitted it. The shared renderer also placed the
checklist after the closing paragraphs.

Online scheduling and rescheduling now retain the exact approved heading,
preparation sentence and all four requested instructions, including custom,
technical and final rounds. Pending online drafts also show the guidance; existing
validation still prevents sending an unconfirmed invitation. The checklist is
placed after interview details and before closing paragraphs/signature.
Completion, rejection, selection and offer emails remain excluded. Existing
in-person and telephone guidance retains its own mode-specific wording.

No subject, dynamic field mapping, recruitment workflow, signature, logo or
branding was changed. The immutable approved HTML reference and generated assets
remain byte-identical; the correction is in the existing runtime adapters.

Verification: 75 focused JavaScript checks passed, including the new exact-text,
round/status/mode, placement and backend MIME regression checks. MIME generation
uses the real backend message builder without calling Gmail. Browser checks on
the isolated synthetic preview verified all four scheduling template options,
pending guidance, exclusions, exact clipboard text and downloaded HTML. Desktop
and mobile screenshots were inspected locally. No real email or office-record
write was performed; no deployment or GitHub push was made.
