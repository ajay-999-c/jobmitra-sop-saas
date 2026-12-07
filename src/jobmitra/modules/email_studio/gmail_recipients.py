"""Draft-only recipient validation using canonical candidate and selected-JD identities."""

import hashlib
import json
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import text

from jobmitra.modules.ats_v2.common import AtsError, one

from . import gmail_service as gmail

COMPANY_TEMPLATES = frozenset({"candidate_submission", "f2f_company"})
CANDIDATE_PRIVATE = frozenset(
    {
        "jobmitra_screening",
        "screening_completed",
        "screening_cleared",
        "not_selected",
        "selected",
        "offer_received",
        "offer_letter",
        "mou",
        "document_request",
        "joined",
    }
)


class Recipient(BaseModel):
    model_config = ConfigDict(extra="forbid")
    type: Literal["TO", "CC", "BCC"] = "TO"
    name: str = Field(default="", max_length=130)
    email: str = Field(max_length=254)
    source: Literal["candidate", "company_contact", "manual"]
    contact_id: str | None = Field(default=None, min_length=1, max_length=200)

    @field_validator("email")
    @classmethod
    def email_address(cls, value):
        try:
            return gmail.address(value.strip())
        except gmail.GmailError as error:
            raise ValueError(error.reason) from None

    @field_validator("name")
    @classmethod
    def header_name(cls, value):
        if any(ord(c) < 32 or ord(c) == 127 for c in value):
            raise ValueError("Recipient names must be single-line text.")
        return value.strip()


def snapshot(conn, settings, candidate_id, job_id=None):
    candidate = one(conn, "candidates", candidate_id)
    job, company, link, contacts = {}, {}, None, []
    joined_on = None
    if job_id:
        job = one(conn, "job_descriptions", job_id)
        link = conn.execute(
            text("SELECT id,joined_on FROM jd_candidates WHERE job_id=:j AND candidate_id=:c"),
            {"j": job_id, "c": candidate_id},
        ).first()
        if link is None:
            raise AtsError("Candidate must belong to the explicitly selected JD.", 409)
        link, joined_on = link
        row = (
            conn.execute(text("SELECT * FROM companies WHERE id=:id"), {"id": job["company_id"]})
            .mappings()
            .one_or_none()
        )
        if row is None:
            raise AtsError("The explicitly selected JD has no available company profile.", 409)
        company = dict(row)
        contacts = [
            {
                "id": str(c["id"]),
                "name": c.get("contact_name") or "",
                "email": c.get("email") or "",
                "is_primary": (
                    str(c["id"]) == str(job["company_contact_id"])
                    if job.get("company_contact_id")
                    else bool(c.get("is_primary_email"))
                ),
            }
            for c in json.loads(company["contacts_json"])
            if not c.get("is_archived")
        ]
        if not any(c["is_primary"] for c in contacts):
            preferred = next((c for c in contacts if c["email"]), None)
            if preferred:
                preferred["is_primary"] = True
    result = {
        "candidate_id": candidate_id,
        "candidate_name": candidate["full_name"],
        "candidate_email": candidate.get("email") or "",
        "job_id": job_id,
        "company_id": str(company["id"]) if company else None,
        "company_name": company.get("company_name") or "",
        "job_title": job.get("title") or candidate.get("job_title") or "",
        "location": job.get("location")
        or (candidate.get("current_city") if not job_id else "")
        or "",
        "contacts": contacts,
        "jd_candidate_id": link,
        "joined_on": joined_on,
        "mode": settings.gmail_mode,
    }
    result["draft_context"] = digest(result)
    return result


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=True).encode()).hexdigest()


def finalize(conn, settings, data):
    from jobmitra.modules.ats_v2.interview_context import validate_communication

    validate_communication(conn, data)
    ctx = snapshot(conn, settings, data.candidate_id, data.job_id)
    from .offer_attachments import for_draft

    if data.template_id == "mou":
        import base64

        from jobmitra.modules.ats_v2 import mou_documents

        from .offer_attachments import OfferAttachment

        if not data.job_id or not data.mou_document_id or data.attachment:
            raise AtsError("Choose a generated candidate MoU before preparing this email.")
        mou_documents.facts(conn, data.job_id, data.candidate_id, selected=True)
        row, blob = mou_documents.read(
            conn,
            mou_documents.ready(settings),
            data.job_id,
            data.candidate_id,
            data.mou_document_id,
        )
        if not row.get("authorized_contract") or row.get("employer") != "e-Friend Technologies":
            raise AtsError("The MoU has no authorized e-Friend Technologies contract.", 409)
        if len(data.recipients or []) != 1 or (
            data.recipients[0].type != "TO"
            or data.recipients[0].source != "candidate"
            or data.recipients[0].email != gmail.address(ctx["candidate_email"])
        ):
            raise AtsError(
                "MoU must be sent exclusively to the selected candidate's registered email."
            )
        data._mou_attachment = OfferAttachment(
            candidate_id=data.candidate_id,
            job_id=data.job_id,
            filename=row["filename"],
            file_base64=base64.b64encode(blob).decode("ascii"),
        )
    if data.offer_document_id:
        import base64

        from jobmitra.modules.ats_v2 import mou_documents, offer_documents

        from .offer_attachments import OfferAttachment

        if (
            data.template_id != "offer_letter"
            or not data.job_id
            or data.attachment
            or data.mou_document_id
        ):
            raise AtsError("Saved Offer PDFs require their canonical Offer Letter context.")
        row, blob = offer_documents.read(
            conn,
            mou_documents.ready(settings),
            data.job_id,
            data.candidate_id,
            data.offer_document_id,
            sending=True,
        )
        data._offer_attachment = OfferAttachment(
            candidate_id=data.candidate_id,
            job_id=data.job_id,
            filename=row["filename"],
            file_base64=base64.b64encode(blob).decode("ascii"),
        )
    attachment = for_draft(data)
    if data.template_id == "offer_letter" and (
        len(data.recipients or []) != 1
        or data.recipients[0].type != "TO"
        or data.recipients[0].source != "candidate"
        or data.recipients[0].email != gmail.address(ctx["candidate_email"])
    ):
        raise AtsError(
            "Offer Letter must be sent exclusively to the selected candidate's registered email."
        )
    if data.template_id in {"offer_letter", "document_request"}:
        if not ctx["jd_candidate_id"]:
            raise AtsError("Select the candidate's JD before preparing an offer letter.")
        link = one(conn, "jd_candidates", ctx["jd_candidate_id"])
        if link["stage_code"] != "SELECTED" or link["selection_outcome"] != "PENDING_JOINING":
            raise AtsError("Offer Letter requires an unresolved company selection.", 409)
        if data.template_id == "document_request":
            from jobmitra.modules.ats_v2.onboarding import check_document_list

            check_document_list(data.html)
    if data.draft_context != ctx["draft_context"]:
        raise AtsError(
            "Candidate, selected JD or company contacts changed. Reload email context.", 409
        )
    if (str(data.company_id) if data.company_id else None) != ctx["company_id"]:
        raise AtsError("Company context must match the explicitly selected JD.", 409)
    if data.template_id in COMPANY_TEMPLATES and not data.job_id:
        raise AtsError("Select a JD and its company before sending this company template.")
    if data.cc or data.bcc:
        raise AtsError("Include Cc and Bcc in the reviewed recipient list, not legacy fields.")
    if settings.gmail_mode == "test":
        allowed = {int(x) for x in settings.gmail_test_job_ids.split(",") if x.strip()}
        if (
            ctx["candidate_name"].casefold().strip() != "pooja jobmitra"
            or ctx["candidate_email"].lower() != gmail.address(settings.gmail_test_recipient)
            or (data.job_id and data.job_id not in allowed)
        ):
            raise AtsError("Test mode requires the approved Pooja candidate and test JD.", 403)
    contacts = {c["id"]: c for c in ctx["contacts"]}
    recipients, seen, warnings = [], set(), []
    for item in data.recipients or []:
        email = gmail.address(item.email)
        if email in seen:
            raise AtsError("Duplicate recipients across To, Cc and Bcc are not permitted.")
        seen.add(email)
        if item.source == "candidate":
            if item.contact_id or email != gmail.address(ctx["candidate_email"]):
                raise AtsError(
                    "Candidate recipient must match the registered candidate email.", 409
                )
        elif item.source == "company_contact":
            contact = contacts.get(str(item.contact_id))
            if not contact or email != gmail.address(contact["email"]):
                raise AtsError("Contact recipient must belong to the selected JD company.", 409)
        elif item.contact_id:
            raise AtsError("A manual recipient cannot claim a canonical contact identity.")
        if settings.gmail_mode == "test" and (
            item.source != "candidate" or email != gmail.address(settings.gmail_test_recipient)
        ):
            raise AtsError("Test mode cannot add or redirect recipients.", 403)
        recipients.append(item.model_dump(mode="json"))
    if not recipients or not any(r["type"] == "TO" for r in recipients):
        raise AtsError("Add at least one valid To recipient.")
    if any(r["source"] == "manual" for r in recipients):
        warnings.append(
            "Manual or edited addresses are not verified master contacts. "
            "Confirm their identity and authorization to receive this draft."
        )
    if data.template_id in COMPANY_TEMPLATES and any(
        r["source"] != "company_contact" for r in recipients
    ):
        warnings.append(
            "This company-facing template may contain confidential company communication. "
            "Confirm that every additional recipient may receive it."
        )
    if data.template_id in CANDIDATE_PRIVATE and any(
        r["source"] != "candidate" for r in recipients
    ):
        warnings.append(
            "This candidate-only or confidential template is addressed to additional recipients. "
            "Confirm candidate privacy before sending."
        )
    if sum(r["type"] != "BCC" for r in recipients) > 1:
        warnings.append(
            "To and Cc recipients can see one another’s names and addresses. "
            "Bcc recipients are hidden from them."
        )
    fields = data.context_fields
    required = {"candidate_name": ctx["candidate_name"], "job_title": ctx["job_title"]}
    private = {"jobmitra_screening", "screening_completed", "screening_cleared", "not_selected"}
    if data.template_id not in private:
        required["company_name"] = ctx["company_name"]
    elif ctx["company_name"]:
        required["job_title"] = re.sub(
            re.escape(ctx["company_name"]),
            "the hiring company",
            required["job_title"],
            flags=re.IGNORECASE,
        )
    for key, canonical in required.items():
        value = fields.get(key, "").strip()
        if not value:
            raise AtsError("Complete the missing context field: " + key.replace("_", " ") + ".")
        canonical_private_title = (
            key == "job_title" and data.template_id in private and value == ctx["job_title"]
        )
        if canonical and value != canonical and not canonical_private_title:
            raise AtsError(
                "Email " + key.replace("_", " ") + " differs from the selected canonical context.",
                409,
            )
        if not canonical:
            warnings.append(
                "A missing "
                + key.replace("_", " ")
                + " was supplied for this draft only. Verify it before sending."
            )
    review = digest(
        {
            "context": ctx["draft_context"],
            "recipients": recipients,
            "fields": fields,
            "subject": data.subject,
            "html": data.html,
            "plain": data.plain,
            "template": data.template_id,
            "communication": data.communication.model_dump(mode="json")
            if data.communication
            else None,
            **({"attachment": attachment} if attachment else {}),
        }
    )
    return ctx, recipients, warnings, review
