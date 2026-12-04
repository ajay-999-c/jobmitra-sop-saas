"""Durable send claims/results in the existing immutable recruitment event log.

One logical history entry per reference, represented by an attempt and at most
one result fact. No schema migration, event update, or recruitment transition.
"""

import hashlib
import json
from datetime import UTC, datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, PrivateAttr, field_validator
from sqlalchemy import text

from jobmitra.modules.ats_v2.common import AtsError, one, utc_now
from jobmitra.modules.ats_v2.database import transaction
from jobmitra.modules.ats_v2.interview_context import Communication

from . import gmail_recipients as delivery
from . import gmail_service as gmail
from .offer_attachments import OfferAttachment, for_draft

TEMPLATES = frozenset(
    {
        "jobmitra_screening",
        "screening_completed",
        "screening_cleared",
        "interview_scheduled",
        "technical_interview",
        "custom_round",
        "round1_completed",
        "round1_cleared",
        "round2_completed",
        "round2_cleared",
        "final_completed",
        "selected",
        "offer_received",
        "offer_letter",
        "mou",
        "document_request",
        "joined",
        "not_selected",
        "candidate_submission",
        "f2f_company",
    }
)
ATTEMPT, RESULT = "EMAIL_SEND_ATTEMPT", "EMAIL_SEND_RESULT"


class SendInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reference: UUID
    candidate_id: int = Field(gt=0)
    job_id: int | None = Field(default=None, gt=0)
    company_id: UUID | None = None
    template_id: str = Field(max_length=60)
    intended_recipient: str = Field(max_length=254)
    actual_recipient: str = Field(max_length=254)
    recipient_context: str | None = Field(default=None, max_length=64)
    subject: str = Field(min_length=1, max_length=200)
    html: str = Field(min_length=1, max_length=200_000)
    plain: str = Field(min_length=1, max_length=30_000)
    # Accepted for defensive stripping; never become MIME headers or history data.
    cc: list[str] = Field(default_factory=list, max_length=100)
    bcc: list[str] = Field(default_factory=list, max_length=100)
    resend_of: UUID | None = None
    confirm_resend: bool = False
    communication: Communication | None = None
    recipients: list[delivery.Recipient] | None = Field(default=None, max_length=50)
    draft_context: str | None = Field(default=None, max_length=64)
    review_digest: str | None = Field(default=None, max_length=64)
    acknowledge_recipient_risk: bool = False
    context_fields: dict[str, str] = Field(default_factory=dict, max_length=8)
    attachment: OfferAttachment | None = None
    offer_document_id: UUID | None = None
    _offer_attachment: OfferAttachment | None = PrivateAttr(default=None)
    mou_document_id: UUID | None = None
    _mou_attachment: OfferAttachment | None = PrivateAttr(default=None)

    @field_validator("subject")
    @classmethod
    def single_subject(cls, value):
        if not value.strip() or any(ord(c) < 32 or ord(c) == 127 for c in value):
            raise ValueError("Use a single-line email subject.")
        return value

    @field_validator("context_fields")
    @classmethod
    def draft_fields(cls, value):
        if set(value) - {"candidate_name", "job_title", "company_name", "location"} or any(
            len(v) > 300 or any(ord(c) < 32 or ord(c) == 127 for c in v) for v in value.values()
        ):
            raise ValueError("Use supported, single-line draft context fields.")
        return value


def history(conn, candidate_id=None):
    rows = conn.execute(
        text(
            "SELECT * FROM recruitment_events WHERE event_type IN "
            "('EMAIL_SEND_ATTEMPT','EMAIL_SEND_RESULT') "
            + ("AND candidate_id=:candidate " if candidate_id else "")
            + "ORDER BY id"
        ),
        {"candidate": candidate_id},
    ).mappings()
    entries = {}
    for row in rows:
        payload = json.loads(row["payload_json"])
        ref = payload["email_reference"]
        if row["event_type"] == ATTEMPT:
            entries[ref] = {
                **payload,
                "created_at": row["created_at"],
                "candidate_id": row["candidate_id"],
                "job_id": row["job_id"],
                "jd_candidate_id": row["jd_candidate_id"],
            }
        elif ref in entries:
            entries[ref].update(payload)
    for entry in entries.values():
        # Crash after the durable claim is never permission to retry. Network calls
        # are bounded to 15s each; after two minutes a missing result is ambiguous.
        if entry["status"] == "Sending":
            age = datetime.now(UTC) - datetime.fromisoformat(
                entry["created_at"].replace("Z", "+00:00")
            )
            if age.total_seconds() > 120:
                entry.update(
                    status="Send outcome unknown",
                    failure_reason="Interrupted send; no automatic retry.",
                )
    return list(entries.values())


def public(entry):
    return {k: v for k, v in entry.items() if k != "fingerprint"}


def _append(conn, event_type, entry):
    conn.execute(
        text(
            "INSERT INTO recruitment_events(candidate_id,job_id,jd_candidate_id,event_type,"
            "payload_json) VALUES(:candidate,:job,:link,:type,:payload)"
        ),
        {
            "candidate": entry["candidate_id"],
            "job": entry["job_id"],
            "link": entry["jd_candidate_id"],
            "type": event_type,
            "payload": json.dumps(entry),
        },
    )


def recipient_context(conn, settings, candidate_id):
    candidate = one(conn, "candidates", candidate_id)
    result = {
        "candidate_id": candidate_id,
        "candidate_name": candidate["full_name"],
        "mode": settings.gmail_mode,
        "allowed": False,
    }
    try:
        intended = gmail.address(candidate.get("email") or "")
    except gmail.GmailError:
        return {**result, "detail": "Candidate has a missing or invalid registered email address."}
    if settings.gmail_mode == "test" and (
        intended != gmail.address(settings.gmail_test_recipient)
        or candidate["full_name"].casefold().strip() != "pooja jobmitra"
    ):
        return {
            **result,
            "detail": "Test mode requires the existing Pooja Jobmitra sample candidate.",
        }
    actual = (
        intended if settings.gmail_mode == "live" else gmail.address(settings.gmail_test_recipient)
    )
    snapshot = json.dumps([settings.gmail_mode, candidate_id, candidate["full_name"], intended])
    return {
        **result,
        "allowed": True,
        "intended_recipient": intended,
        "actual_recipient": actual,
        "recipient_context": hashlib.sha256(snapshot.encode()).hexdigest(),
    }


def _context(conn, settings, data):
    if data.template_id in {"offer_letter", "mou", "document_request"}:
        name = {"mou": "MoU", "document_request": "Document Request"}.get(
            data.template_id, "Offer Letter"
        )
        raise AtsError(name + " requires explicit recipient and attachment review.")
    if data.template_id not in TEMPLATES:
        raise AtsError("This template remains a manual/copy email workflow.")
    if data.template_id in delivery.COMPANY_TEMPLATES:
        raise AtsError("Company templates require explicit recipient review.")
    recipient = recipient_context(conn, settings, data.candidate_id)
    if not recipient["allowed"]:
        raise AtsError(recipient["detail"], 403 if settings.gmail_mode == "test" else 422)
    if gmail.address(data.intended_recipient) != recipient["intended_recipient"]:
        raise AtsError(
            "Recipient differs from the candidate's registered email. Reload candidate details.",
            409,
        )
    if gmail.address(data.actual_recipient) != recipient["actual_recipient"]:
        raise AtsError("The confirmed recipient cannot be overridden.", 403)
    if (settings.gmail_mode == "live" or data.recipient_context is not None) and (
        data.recipient_context != recipient["recipient_context"]
    ):
        raise AtsError("Candidate recipient context has changed. Reopen the candidate email.", 409)
    if settings.gmail_mode == "test" and (
        "pooja" not in data.plain.casefold() or "pooja" not in data.html.casefold()
    ):
        raise AtsError("Review the existing sample candidate's populated email preview.")
    link, company = None, None
    if data.job_id:
        allowed = {int(x) for x in settings.gmail_test_job_ids.split(",") if x.strip()}
        if settings.gmail_mode == "test" and data.job_id not in allowed:
            raise AtsError(
                "This JD is not explicitly approved as synthetic Gmail test context.", 403
            )
        job = one(conn, "job_descriptions", data.job_id)
        company = job["company_id"]
        link = conn.execute(
            text("SELECT id FROM jd_candidates WHERE job_id=:j AND candidate_id=:c"),
            {"j": data.job_id, "c": data.candidate_id},
        ).scalar_one_or_none()
        if link is None:
            raise AtsError("Candidate must belong to the specified JD.", 409)
    if (str(data.company_id) if data.company_id else None) != company:
        raise AtsError("Company context must match the canonical JD.")
    return link, company, recipient


def review(engine, settings, data):
    if data.template_id not in TEMPLATES or data.recipients is None:
        raise AtsError("Choose a supported template and review its recipients.")
    with engine.connect() as conn:
        _, recipients, warnings, digest = delivery.finalize(conn, settings, data)
    gmail.message(settings, data, str(data.reference), recipients=recipients)
    return {
        "recipients": recipients,
        "warnings": warnings,
        "review_digest": digest,
        **(
            {"attachment": for_draft(data)}
            if data.attachment or data.mou_document_id or data.offer_document_id
            else {}
        ),
    }


def dispatch(engine, settings, data):
    gmail.validate_configuration(settings)
    if not settings.gmail_enabled:
        raise AtsError("Gmail sending is disabled.", 403)
    ref, digest = str(data.reference), gmail.fingerprint(data, mode=settings.gmail_mode)
    # Serialize only the short claim transaction, never hold it over Gmail I/O.
    with transaction(engine) as conn:
        entries = history(conn)
        fingerprints = {digest}
        # A UI upgrade cannot turn an earlier single-candidate send into permission
        # to send it again. Legacy durable claims retain their original hash.
        if data.recipients and len(data.recipients) == 1 and data.recipients[0].type == "TO":
            old = data.model_copy(update={"recipients": None, "context_fields": {}})
            fingerprints.add(gmail.fingerprint(old, mode=settings.gmail_mode))
        existing = next((e for e in entries if e["email_reference"] == ref), None)
        if existing:
            if existing["fingerprint"] not in fingerprints:
                raise AtsError("This send reference was already used for different content.", 409)
            return public(existing)
        previous = next((e for e in reversed(entries) if e["fingerprint"] in fingerprints), None)
        if data.resend_of:
            prior = next((e for e in entries if e["email_reference"] == str(data.resend_of)), None)
            if (
                not data.confirm_resend
                or not prior
                or prior["candidate_id"] != data.candidate_id
                or prior["job_id"] != data.job_id
                or prior["status"] == "Sending"
            ):
                raise AtsError(
                    "Resend needs a separate confirmation of a completed/unknown attempt.", 409
                )
            # Two concurrent resend clicks with different references still share
            # one parent claim. Another resend must explicitly reference its result.
            child = next((e for e in entries if e.get("resend_of") == str(data.resend_of)), None)
            if child:
                if child["fingerprint"] != digest:
                    raise AtsError("This resend was already claimed with different content.", 409)
                return public(child)
        elif previous:
            return public(previous)
        if (data.mou_document_id or data.offer_document_id) and not data.resend_of:
            # Editing the subject/body or allocating a fresh request key must not
            # resend the same immutable contract after acceptance/unknown outcome.
            prior_document = next(
                (
                    e
                    for e in reversed(entries)
                    if e["candidate_id"] == data.candidate_id
                    and e["job_id"] == data.job_id
                    and e.get("attachment", {}).get("document_id")
                    == str(data.mou_document_id or data.offer_document_id)
                ),
                None,
            )
            if prior_document:
                return public(prior_document)
        finalized = None
        if data.recipients is not None:
            if data.template_id not in TEMPLATES:
                raise AtsError("Unsupported email template.")
            ctx, finalized, warnings, reviewed = delivery.finalize(conn, settings, data)
            if data.review_digest != reviewed or (warnings and not data.acknowledge_recipient_risk):
                raise AtsError(
                    "Review and explicitly confirm the finalized recipients and warnings.", 409
                )
            link, company = ctx["jd_candidate_id"], ctx["company_id"]
            first = next(r["email"] for r in finalized if r["type"] == "TO")
            recipient = {"intended_recipient": first, "actual_recipient": first}
            raw = gmail.message(settings, data, ref, recipients=finalized)
        else:
            link, company, recipient = _context(conn, settings, data)
            raw = gmail.message(settings, data, ref, recipient=recipient["actual_recipient"])
        entry = {
            "email_reference": ref,
            "fingerprint": digest,
            "template_id": data.template_id,
            "candidate_id": data.candidate_id,
            "job_id": data.job_id,
            "company_id": company,
            "jd_candidate_id": link,
            "intended_recipient": recipient["intended_recipient"],
            "actual_recipient": recipient["actual_recipient"],
            "subject": data.subject,
            "test_mode": settings.gmail_mode == "test",
            "delivery_mode": settings.gmail_mode,
            "sent_by": None,
            "actor_context": (
                "Office LAN shared authorization; individual identity unverified"
                if settings.gmail_deployment == "windows_office"
                else "Local Mac development; individual identity unverified"
            ),
            "status": "Sending",
            "sent_at": None,
            "gmail_message_id": None,
            "gmail_thread_id": None,
            "failure_reason": None,
            "resend_of": str(data.resend_of) if data.resend_of else None,
        }
        if finalized is not None:
            entry.update(
                recipients=finalized,
                context_fields=data.context_fields,
                recipient_warnings=warnings,
                review_digest=reviewed,
                communication=data.communication.model_dump(mode="json")
                if data.communication
                else None,
            )
        if (
            data.attachment is not None
            or data.mou_document_id is not None
            or data.offer_document_id is not None
        ):
            entry["attachment"] = for_draft(data)
        _append(conn, ATTEMPT, entry)
    # The claim is committed even if the process dies or the client disconnects.
    try:
        result = gmail.send(settings, raw)
        entry.update(
            status="Accepted by Gmail",
            sent_at=utc_now(),
            gmail_message_id=result["message_id"],
            gmail_thread_id=result["thread_id"],
        )
    except gmail.GmailError as error:
        entry.update(
            status="Send outcome unknown" if error.unknown else "Failed",
            failure_reason=error.reason,
            reconnect_required=error.reconnect,
        )
    with transaction(engine) as conn:
        _append(conn, RESULT, entry)
    return public(entry)
