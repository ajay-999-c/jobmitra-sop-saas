# Shared email clipboard correction

## Confirmed causes

The unmodified office V12 composer was inspected through its actual HTTP origin.
Changing a standalone candidate draft to Selected asynchronously loaded the approved
selection template and called `refreshContext({})`. That empty refresh cleared the
entered company name. Subsequent content validation could reject copying while
an earlier subject remained in the system clipboard and the old “Subject copied”
integrated status remained visible. The original behavior was reproduced on Mac
Chromium against the office application without saving a record.

Additional legacy standalone/proposal handlers treated `execCommand('copy') === true`
as proof that the intended rich body was delivered. Fault-injection checks confirm
that this can falsely report formatted-copy success while earlier clipboard data
remains. The V12 and standalone paths previously used different implementations.
Copying only the first preview child also omitted recruiter-added sibling content.
No duplicate control IDs were found in the inspected office composers; duplicate
IDs now fail closed rather than select an arbitrary control.

## Correction and compatibility

`email-clipboard.mjs` owns explicit subject, plain-body and formatted-body payloads.
A formatted payload contains the complete current email body, with computed paint
styles inlined on a clone; the approved preview and original files are not changed.
The clone preserves tables, borders, colours, hyperlinks, signatures and images.
The preview container ID is omitted from the copied wrapper. Subject copying never
adds HTML, and rich copying never falls back to a plain-only clipboard write.

The native copy-event path focuses an owned editable selection, supplies both MIME
representations explicitly, verifies their data and cancels competing copy handlers.
A false return or missing/failed copy event cannot produce a success message. The
modern Clipboard API remains a fallback where supported. Overlapping asynchronous
copies are rejected. Existing content/confidentiality validation remains in force;
a rejected copy now replaces stale success text with an explicit warning. Manual
body selection remains available when the browser prevents automatic delivery.

The office `http://192.168.1.51:8000` origin is an insecure context: modern
`navigator.clipboard` was unavailable in the inspected browser. The native
user-initiated copy-event mechanism worked with real rich paste. Browser security
settings, origin trust, CORS and authentication were not changed. Browser support
varies; consult [Clipboard API](https://developer.mozilla.org/en-US/docs/Web/API/Clipboard_API)
and [execCommand](https://developer.mozilla.org/en-US/docs/Web/API/Document/execCommand).

Selection refresh now updates only explicitly supplied fields, including explicit
empty strings needed to clear confidential context. It preserves existing edited
fields for an empty refresh. Copying is blocked with a visible message while an
asynchronous template/context load is pending. Stale loads cannot replace a newer
draft. Gmail recipient and send validation remain separate and unchanged.

The three standalone routes inject only the shared behavior adapter and a bridge
to their original validation. Tests remove those two known adapter insertions and
require every remaining approved source byte to match, including CRLF and UTF-8.
Original approved HTML files, email wording, subjects and template designs remain
unchanged. The legacy plain-text recipient/subject/body tools use the same delivery
primitive without introducing rich formatting into their text-only workflow.

## Individual browser verification

Mac Chromium used real system-clipboard copy/paste on the actual office HTTP origin.
Only the private verification browser received local asset overrides; the office
server, NSSM, private ENV and data were not deployed or changed. Mutation requests
were blocked in that browser and no email was sent. This is not native Windows or
Gmail/Word paste verification.

Both subject and formatted-body buttons were exercised independently for all 20
V12 dropdown templates:

| Template ID | Result |
| --- | --- |
| `jobmitra_screening` | Passed |
| `screening_completed` | Passed |
| `screening_cleared` | Passed |
| `interview_scheduled` | Passed |
| `technical_interview` | Passed |
| `custom_round` | Passed |
| `round1_completed` | Passed |
| `round1_cleared` | Passed |
| `round2_completed` | Passed |
| `round2_cleared` | Passed |
| `final_completed` | Passed |
| `selected` | Passed |
| `offer_letter` | Passed |
| `mou` | Passed |
| `document_request` | Passed |
| `offer_received` | Passed |
| `joined` | Passed |
| `not_selected` | Passed |
| `candidate_submission` | Passed |
| `f2f_company` | Passed |

Each V12 case checked a previous subject, complete body text, real pasted HTML/table,
bold text, hyperlink and a fresh recruiter edit outside the first preview table.
The twelve standalone update options and the standalone submission/proposal tools
also passed, as did the dedicated V12 submission/proposal entry points: 36 cases,
72 individually exercised copy buttons. Fault injection confirmed accurate failure
status for missing required fields and a browser returning true without a copy event.
Unit checks cover plain-body delivery, denied modern access, unsupported HTML,
concurrent copying and duplicate controls. MIME regression checks construct mail
locally; no Gmail API request is sent.

No distinct JD Sharing, Candidate Payment Follow-up or Company Payment Follow-up
email template was found in the current template registry. This correction does
not invent templates or enable the deferred invoice/reminder features.

## Remaining native acceptance

After the reviewed code is available in an approved Windows test checkout, use
Chrome on the office HTTP origin. Copy a subject, then copy each applicable email
body and paste into a new **unsent** Gmail draft and a new Word document. Verify
logo, red tables/borders/background, bold headings, links, paragraph spacing,
signature and the latest edits; verify no subject text is prepended to the body.
Confirm blocked copying displays a warning rather than a stale success message.
Do not send the draft. Report browser/version and any paste-format limitation.
Native Windows Gmail/Word verification remains pending and must not be represented
as passed based on the Mac checks.
