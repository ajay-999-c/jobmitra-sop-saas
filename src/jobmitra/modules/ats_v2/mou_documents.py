"""Candidate/JD-scoped immutable contracts in the existing event/document stores."""

import hashlib
import json
import re
from datetime import date
from typing import Literal
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import text

from . import mou_pdf, proposal_storage, unified
from .common import AtsError, one, utc_now
from .database import transaction

GENERATED = "MOU_GENERATED"
LIMIT = 5 * 1024 * 1024


class Terms(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    candidate_name: str = Field(min_length=1, max_length=120)
    mou_date: date
    position: str = Field(min_length=1, max_length=120)
    client_name: str = Field(min_length=1, max_length=180)
    proposed_joining_date: date
    contract_duration_months: int = Field(ge=1, le=120, strict=True)
    monthly_ctc_amount: int = Field(ge=1, le=999_999_999, strict=True)
    work_schedule: str = Field(min_length=1, max_length=240)
    probation_period: str = Field(min_length=1, max_length=25)
    signatory_designation: str = Field(min_length=1, max_length=100)

    @field_validator("*", mode="before")
    @classmethod
    def controls(cls, value):
        if isinstance(value, str) and re.search(r"[\x00-\x1f\x7f]", value):
            raise ValueError("Use plain single-line employment details.")
        return value

    @field_validator("probation_period")
    @classmethod
    def probation(cls, value):
        match = re.fullmatch(r"(\d{1,3})(?:\s*[-–]\s*(\d{1,3}))?", value)
        if not match:
            raise ValueError("Use probation days, such as 30 or 15–30.")
        start, end = int(match[1]), int(match[2] or match[1])
        if not 0 <= start <= end <= 365:
            raise ValueError("Probation days must be ordered and between 0 and 365.")
        return str(start) + ("–" + str(end) if end != start else "")


class Generate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    terms: Terms
    expected_context: str = Field(pattern=r"^[a-f0-9]{64}$")
    reviewed: Literal[True]
    authorized_contract: Literal[True]
    idempotency_key: UUID


def ready(settings):
    if not settings.unified_v12_proposals_enabled:
        raise AtsError("Enable the existing private PDF document workflow for MoUs.", 503)
    return proposal_storage.checked_root(settings.unified_v12_proposal_storage_root)


def facts(conn, job_id, candidate_id, *, selected=False):
    candidate = one(conn, "candidates", candidate_id)
    job = one(conn, "job_descriptions", job_id)
    link = (
        conn.execute(
            text("SELECT * FROM jd_candidates WHERE job_id=:j AND candidate_id=:c"),
            {"j": job_id, "c": candidate_id},
        )
        .mappings()
        .first()
    )
    if link is None:
        raise AtsError("The candidate does not belong to this JD.", 404)
    if selected and (
        job["status"] != "ACTIVE"
        or link["stage_code"] != "SELECTED"
        or link["selection_outcome"] != "PENDING_JOINING"
    ):
        raise AtsError("MoU generation and sending require an active unresolved selection.", 409)
    payload = [dict(link), job, candidate["full_name"], candidate.get("email")]
    return {
        "candidate_id": candidate_id,
        "job_id": job_id,
        "jd_candidate_id": link["id"],
        "candidate_name": candidate["full_name"],
        "email": candidate.get("email") or "",
        "job_title": job["title"],
        "company_id": job["company_id"],
        "expected_context": hashlib.sha256(
            json.dumps(payload, sort_keys=True, default=str).encode()
        ).hexdigest(),
    }


def context(engine, job_id, candidate_id):
    with engine.connect() as conn:
        result = facts(conn, job_id, candidate_id, selected=True)
    return {**result, "today": unified.office_today().isoformat()}


def records(conn, job_id, candidate_id):
    return [
        json.loads(r[0])
        for r in conn.execute(
            text(
                "SELECT payload_json FROM recruitment_events WHERE job_id=:j AND candidate_id=:c "
                "AND event_type='MOU_GENERATED' ORDER BY id DESC"
            ),
            {"j": job_id, "c": candidate_id},
        )
    ]


def record(conn, job_id, candidate_id, document_id):
    facts(conn, job_id, candidate_id)
    found = next(
        (r for r in records(conn, job_id, candidate_id) if r["id"] == str(document_id)), None
    )
    if found is None:
        raise AtsError("MoU does not belong to the selected candidate and JD.", 404)
    return found


def public(row):
    return {k: v for k, v in row.items() if k not in {"storage_key", "request_hash", "request_key"}}


def history(engine, job_id, candidate_id):
    from jobmitra.modules.email_studio.gmail_history import history as email_history

    with engine.connect() as conn:
        facts(conn, job_id, candidate_id)
        emails = email_history(conn, candidate_id)
        rows = records(conn, job_id, candidate_id)
        result = []
        for row in rows:
            accepted = any(
                e["job_id"] == job_id
                and e["status"] == "Accepted by Gmail"
                and e.get("attachment", {}).get("document_id") == row["id"]
                and e["attachment"].get("sha256") == row["sha256"]
                for e in emails
            )
            result.append(
                {**public(row), "status": "MoU sent" if accepted else "MoU ready to send"}
            )
    return {"items": result}


def words(value):
    small = (
        "Zero One Two Three Four Five Six Seven Eight Nine Ten Eleven Twelve "
        "Thirteen Fourteen Fifteen Sixteen Seventeen Eighteen Nineteen"
    ).split()
    tens = "Zero Ten Twenty Thirty Forty Fifty Sixty Seventy Eighty Ninety".split()
    if value < 20:
        return small[value]
    if value < 100:
        return tens[value // 10] + (" " + words(value % 10) if value % 10 else "")
    for amount, label in [
        (10_000_000, "Crore"),
        (100_000, "Lakh"),
        (1000, "Thousand"),
        (100, "Hundred"),
    ]:
        if value >= amount:
            return (
                words(value // amount)
                + " "
                + label
                + (" " + words(value % amount) if value % amount else "")
            )


def values(terms):
    result = terms.model_dump(mode="json")
    for key in ["mou_date", "proposed_joining_date"]:
        day = date.fromisoformat(result[key])
        result[key] = f"{day.day:02d} {day:%B %Y}"
    amount = str(terms.monthly_ctc_amount)
    tail, head = amount[-3:], amount[:-3]
    groups = []
    while head:
        groups.insert(0, head[-2:])
        head = head[:-2]
    result["monthly_ctc_amount"] = ",".join([*groups, tail])
    result["monthly_ctc_words"] = "Rupees " + words(terms.monthly_ctc_amount) + " Only"
    result["probation_period"] += " day" if terms.probation_period == "1" else " days"
    return result


def validate_context(conn, job_id, candidate_id, expected):
    ctx = facts(conn, job_id, candidate_id, selected=True)
    if ctx["expected_context"] != expected:
        raise AtsError("Candidate, selection or JD details changed. Reopen Generate MoU.", 409)
    return ctx


def preview(engine, job_id, candidate_id, terms, expected, *, pdf=False):
    with engine.connect() as conn:
        validate_context(conn, job_id, candidate_id, expected)
    return mou_pdf.render(values(terms)) if pdf else mou_pdf.html(values(terms))


def read(conn, root, job_id, candidate_id, document_id):
    row = record(conn, job_id, candidate_id, document_id)
    blob = proposal_storage.read(root, row["storage_key"], LIMIT + 1)
    if len(blob) != row["size"] or hashlib.sha256(blob).hexdigest() != row["sha256"]:
        raise AtsError("Stored MoU checksum or size mismatch. Nothing attached.", 503)
    return row, blob


def generate(engine, job_id, candidate_id, data, role, root):
    fingerprint = hashlib.sha256(
        json.dumps([job_id, candidate_id, data.model_dump(mode="json")], sort_keys=True).encode()
    ).hexdigest()
    key, published = str(uuid4()) + ".pdf", False
    try:
        with transaction(engine) as conn:
            # Global request-key ownership prevents cross-candidate retries.
            prior = conn.execute(
                text(
                    "SELECT payload_json FROM recruitment_events WHERE "
                    "json_extract(payload_json,'$.request_key')=:key AND event_type='MOU_GENERATED'"
                ),
                {"key": str(data.idempotency_key)},
            ).scalar_one_or_none()
            if prior:
                prior = json.loads(prior)
                if prior["request_hash"] != fingerprint:
                    raise AtsError("This MoU request key was used for different details.", 409)
                read(conn, root, job_id, candidate_id, prior["id"])
                return public(prior)
            ctx = validate_context(conn, job_id, candidate_id, data.expected_context)
            blob = mou_pdf.render(values(data.terms))
            if len(blob) > LIMIT:
                raise AtsError("Generated MoU exceeds the private attachment size limit.", 413)
            row = {
                "id": key[:-4],
                "version": len(records(conn, job_id, candidate_id)) + 1,
                "candidate_id": candidate_id,
                "job_id": job_id,
                "filename": "Jobmitra-MoU-" + key,
                "size": len(blob),
                "sha256": hashlib.sha256(blob).hexdigest(),
                "storage_key": key,
                "request_key": str(data.idempotency_key),
                "request_hash": fingerprint,
                "terms": data.terms.model_dump(mode="json"),
                "template_sha256": mou_pdf.TEMPLATE_SHA,
                "created_at": utc_now(),
                "actor_context": role,
                "reviewed": True,
                "authorized_contract": True,
                "employer": "e-Friend Technologies",
                "employment_type": "Contract",
            }
            proposal_storage.publish(root, key, blob)
            published = True
            conn.execute(
                text(
                    "INSERT INTO recruitment_events(candidate_id,job_id,jd_candidate_id,"
                    "event_type,payload_json) VALUES(:c,:j,:link,'MOU_GENERATED',:payload)"
                ),
                {
                    "c": candidate_id,
                    "j": job_id,
                    "link": ctx["jd_candidate_id"],
                    "payload": json.dumps(row),
                },
            )
        return public(row)
    except Exception:
        if published:
            # Retain on uncertain commit: never delete a possibly referenced version.
            try:
                with engine.connect() as conn:
                    referenced = any(
                        r["id"] == key[:-4] for r in records(conn, job_id, candidate_id)
                    )
                if not referenced:
                    proposal_storage.remove(root, key)
            except Exception:
                pass
        raise
