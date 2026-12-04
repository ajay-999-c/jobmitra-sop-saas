"""Immutable candidate/JD Offer PDFs in the existing private document store."""

import hashlib
import json
from typing import Literal
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text

from ..email_studio.offer_attachments import MAX_BYTES, OfferAttachment
from . import mou_documents, onboarding_store, proposal_storage, request_receipts
from .common import AtsError, utc_now
from .database import transaction


class Upload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    idempotency_key: UUID
    expected_context: str = Field(pattern=r"^[a-f0-9]{64}$")
    attachment: OfferAttachment
    reviewed: Literal[True]


class Remove(BaseModel):
    model_config = ConfigDict(extra="forbid")
    idempotency_key: UUID
    expected_context: str = Field(pattern=r"^[a-f0-9]{64}$")
    confirmed: Literal[True]
    note: str = Field(min_length=1, max_length=3000)


def record(conn, job_id, candidate_id, document_id):
    ctx = mou_documents.facts(conn, job_id, candidate_id)
    onboarding_store.require(conn)
    row = (
        conn.execute(
            text("SELECT * FROM onboarding_offer_documents WHERE id=:id AND jd_candidate_id=:l"),
            {"id": str(document_id), "l": ctx["jd_candidate_id"]},
        )
        .mappings()
        .first()
    )
    if row is None:
        raise AtsError("Offer PDF does not belong to this candidate and JD.", 404)
    return dict(row)


def public(row):
    return {
        **{k: v for k, v in row.items() if k not in {"storage_key", "request_key", "request_hash"}},
        "size": row["pdf_size"],
        "sha256": row["pdf_sha256"],
    }


def history(engine, job_id, candidate_id):
    from ..email_studio.gmail_history import history as email_history

    with engine.connect() as conn:
        ctx = mou_documents.facts(conn, job_id, candidate_id)
        onboarding_store.require(conn)
        rows = (
            conn.execute(
                text(
                    "SELECT d.*,a.id AS removal_id FROM onboarding_offer_documents d LEFT JOIN "
                    "onboarding_document_actions a ON a.document_id=d.id WHERE "
                    "d.jd_candidate_id=:l ORDER BY d.version DESC"
                ),
                {"l": ctx["jd_candidate_id"]},
            )
            .mappings()
            .all()
        )
        emails = email_history(conn, candidate_id)
        return {
            "items": [
                {
                    **public(dict(r)),
                    "status": "Removed from active draft"
                    if r["removal_id"]
                    else "Offer Letter sent"
                    if any(
                        e["job_id"] == job_id
                        and e["status"] == "Accepted by Gmail"
                        and (e.get("attachment") or {}).get("document_id") == r["id"]
                        and e["attachment"].get("sha256") == r["pdf_sha256"]
                        for e in emails
                    )
                    else "Offer Letter ready to send",
                }
                for r in rows
            ]
        }


def read(conn, root, job_id, candidate_id, document_id, *, sending=False):
    row = record(conn, job_id, candidate_id, document_id)
    if sending:
        mou_documents.facts(conn, job_id, candidate_id, selected=True)
        removed = conn.scalar(
            text("SELECT count(*) FROM onboarding_document_actions WHERE document_id=:id"),
            {"id": row["id"]},
        )
        latest = conn.scalar(
            text("SELECT max(version) FROM onboarding_offer_documents WHERE jd_candidate_id=:id"),
            {"id": row["jd_candidate_id"]},
        )
        if removed or latest != row["version"]:
            raise AtsError(
                "This offer version was replaced or removed. Review the current PDF.", 409
            )
    blob = proposal_storage.read(root, row["storage_key"], MAX_BYTES + 1)
    if len(blob) != row["pdf_size"] or hashlib.sha256(blob).hexdigest() != row["pdf_sha256"]:
        raise AtsError("Stored Offer PDF checksum or size mismatch. Nothing attached.", 503)
    return public(row), blob


def upload(engine, job_id, candidate_id, data, role, root):
    if (data.attachment.candidate_id, data.attachment.job_id) != (candidate_id, job_id):
        raise AtsError("Offer upload belongs to a different candidate or JD.", 409)
    blob, mime = data.attachment.checked
    if mime != "application/pdf":
        raise AtsError("Upload an existing Offer Letter PDF.")
    payload = {
        "job": job_id,
        "candidate": candidate_id,
        "expected_context": data.expected_context,
        **data.attachment.metadata(),
    }
    key, published = str(uuid4()) + ".pdf", False
    try:
        with transaction(engine) as conn:
            onboarding_store.require(conn)
            prior = request_receipts.replay(conn, "offer-upload", payload)
            if prior:
                row, _ = read(conn, root, job_id, candidate_id, prior)
                return row
            ctx = mou_documents.validate_context(conn, job_id, candidate_id, data.expected_context)
            latest = (
                conn.execute(
                    text(
                        "SELECT d.*,EXISTS(SELECT 1 FROM onboarding_document_actions a "
                        "WHERE a.document_id=d.id) AS removed FROM onboarding_offer_documents d "
                        "WHERE jd_candidate_id=:l "
                        "ORDER BY version DESC LIMIT 1"
                    ),
                    {"l": ctx["jd_candidate_id"]},
                )
                .mappings()
                .first()
            )
            if (
                latest
                and not latest["removed"]
                and latest["filename"] == data.attachment.filename
                and latest["pdf_size"] == len(blob)
                and latest["pdf_sha256"] == hashlib.sha256(blob).hexdigest()
            ):
                # Verify the preserved bytes even for a retry with a fresh client request key.
                found, _ = read(conn, root, job_id, candidate_id, latest["id"], sending=True)
                request_receipts.record(
                    conn,
                    "offer-upload",
                    payload,
                    latest["id"],
                    candidate_id=candidate_id,
                    job_id=job_id,
                )
                return found
            version = conn.scalar(
                text(
                    "SELECT coalesce(max(version),0)+1 FROM onboarding_offer_documents "
                    "WHERE jd_candidate_id=:l"
                ),
                {"l": ctx["jd_candidate_id"]},
            )
            row = {
                "id": key[:-4],
                "jd_candidate_id": ctx["jd_candidate_id"],
                "version": version,
                "storage_key": key,
                "filename": data.attachment.filename,
                "pdf_size": len(blob),
                "pdf_sha256": hashlib.sha256(blob).hexdigest(),
                "created_at": utc_now(),
                "actor_context": role,
                "request_key": str(data.idempotency_key),
                "request_hash": request_receipts.digest("offer-upload", payload),
            }
            proposal_storage.publish(root, key, blob)
            published = True
            conn.execute(
                text(
                    "INSERT INTO onboarding_offer_documents("
                    + ",".join(row)
                    + ") VALUES("
                    + ",".join(":" + k for k in row)
                    + ")"
                ),
                row,
            )
            conn.execute(
                text(
                    "INSERT INTO recruitment_events(candidate_id,job_id,jd_candidate_id,"
                    "event_type,payload_json) "
                    "VALUES(:c,:j,:l,'OFFER_PDF_UPLOADED',:payload)"
                ),
                {
                    "c": candidate_id,
                    "j": job_id,
                    "l": ctx["jd_candidate_id"],
                    "payload": json.dumps(
                        {
                            **public(row),
                            "actor_context": role,
                            "summary": "Offer Letter PDF uploaded",
                        }
                    ),
                },
            )
            request_receipts.record(
                conn, "offer-upload", payload, row["id"], candidate_id=candidate_id, job_id=job_id
            )
        return public(row)
    except Exception:
        if published:
            try:
                with engine.connect() as conn:
                    referenced = conn.scalar(
                        text(
                            "SELECT count(*) FROM onboarding_offer_documents WHERE storage_key=:k"
                        ),
                        {"k": key},
                    )
                if not referenced:
                    proposal_storage.remove(root, key)
            except Exception:
                pass  # Preserve bytes when the commit outcome cannot be established.
        raise


def remove(engine, job_id, candidate_id, document_id, data, role):
    from ..email_studio.gmail_history import history as email_history

    payload = {
        "job": job_id,
        "candidate": candidate_id,
        "document": str(document_id),
        **data.model_dump(mode="json"),
    }
    with transaction(engine) as conn:
        if request_receipts.replay(conn, "offer-remove", payload):
            return {"removed": True}
        row = record(conn, job_id, candidate_id, document_id)
        mou_documents.validate_context(conn, job_id, candidate_id, data.expected_context)
        if any(
            e["job_id"] == job_id and (e.get("attachment") or {}).get("document_id") == row["id"]
            for e in email_history(conn, candidate_id)
        ):
            raise AtsError(
                "An email attempt references this PDF. Preserve it and upload a new version.", 409
            )
        prior = conn.scalar(
            text("SELECT count(*) FROM onboarding_document_actions WHERE document_id=:id"),
            {"id": row["id"]},
        )
        if not prior:
            conn.execute(
                text(
                    "INSERT INTO onboarding_document_actions(id,document_id,action,note,"
                    "created_at,actor_context,request_key,request_hash) "
                    "VALUES(:id,:doc,'REMOVE',:note,:at,:actor,:key,:hash)"
                ),
                {
                    "id": str(uuid4()),
                    "doc": row["id"],
                    "note": data.note,
                    "at": utc_now(),
                    "actor": role,
                    "key": str(data.idempotency_key),
                    "hash": request_receipts.digest("offer-remove", payload),
                },
            )
        request_receipts.record(
            conn, "offer-remove", payload, row["id"], candidate_id=candidate_id, job_id=job_id
        )
    return {"removed": True}
