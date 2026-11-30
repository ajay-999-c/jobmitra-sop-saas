# Shared candidate registration

Candidate Desk and the JD Candidate Pipeline use `candidate-registration.mjs`.
The former Candidate Paste page is a compatibility entry point for the same
workspace. Candidate Desk has Dashboard, Candidates, JD Pools and Resumes tabs.
The original approved HTML is immutable; generator adapters own this integration.

The optional paste panel uses the existing Foundit/Naukri/header preview service.
Previews and duplicate lookups never save candidates. Manual corrections survive
subsequent previews, original text remains in paste provenance, and ambiguous
contacts require review. Manual registration retains its required mobile field;
email-only pasted registrations retain the existing contact validation.

The right panel reuses the full-profile field definitions and value conversion.
Skills and optional enrichment stay populated when collapsed. New salary periods
default to Monthly; parsed Annual periods remain Annual. Experience is reviewed
in years and normalized to whole months, with the stored month count shown.
Existing profile editing and records are unchanged.

## Persistence and recovery

- Manual entry calls the existing `/api/v12/approved/registration` API. Optional
  enrichment is validated with the existing `Extra` model and retained in the
  immutable registration event. Candidate creation and its optional original
  resume remain one server transaction.
- Pasted entry calls the existing `/foundit/candidates` intake API. Original
  resume upload then uses the canonical resume service and its retry receipt.
- Both paths share the same contact matcher and debounce controller. Names alone
  never block registration. Backend contact checks remain authoritative.
- JD registration captures the canonical JD ID, job title and company at open.
  The Candidate Pool search toolbar opens the modal over JD Tracking, retaining
  the selected JD, stage, query and scroll position on success, Cancel or Close.
  `Save & Add to JD` calls the existing `/jobs/{id}/attach` adapter. Its canonical
  Pool-to-Contact initialization and already-attached behavior are unchanged.
- A confirmed candidate ID is retained through upload/attachment/refresh failure.
  The form freezes the saved inputs and offers `Retry remaining steps`, resuming
  without another registration. Server receipts protect uncertain retries.
  If the browser is closed, the existing profile/duplicate lookup provides the
  recovery path; no candidate is deleted to compensate for an attachment failure.
- An explicit `View Existing Profile` from a JD opens a separate tab so that the
  current JD and registration draft remain in place.
- `Add Existing Candidate to JD` attaches only that existing canonical identity;
  it never copies profile fields or uploads a replacement resume.

No schema migration, browser-local persistence, external AI call or email send
is part of this workflow. Restart an already-running backend after updating the
code so it recognizes the optional registration enrichment payload.
