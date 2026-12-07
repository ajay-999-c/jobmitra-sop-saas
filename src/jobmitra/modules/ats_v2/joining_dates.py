"""Audited canonical corrections, without replaying joining or changing finances."""

import json
from datetime import date, timedelta
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text

from . import joining_date_store as store
from . import onboarding_store, unified
from . import request_receipts as receipts
from .common import AtsError, utc_now
from .database import transaction


class Correction(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    idempotency_key: UUID
    expected_joined_on: date
    expected_financial_context: str = Field(pattern=r"^[0-9a-f]{64}$")
    joined_on: date
    actor_name: str = Field(min_length=2, max_length=120)
    reason: str = Field(min_length=5, max_length=2000)
    conflicts_reviewed: bool = False
    confirmed: Literal[True]


def member(conn, job_id, candidate_id):
    row = (
        conn.execute(
            text(
                "SELECT l.*,c.full_name AS candidate_name,j.title AS job_title "
                "FROM jd_candidates l JOIN candidates c ON c.id=l.candidate_id "
                "JOIN job_descriptions j ON j.id=l.job_id "
                "WHERE l.job_id=:j AND l.candidate_id=:c"
            ),
            {"j": job_id, "c": candidate_id},
        )
        .mappings()
        .first()
    )
    if row is None:
        raise AtsError("Candidate does not belong to this JD.", 404)
    if (
        row["selection_outcome"] != "JOINED_CONFIRMED"
        or row["stage_code"] != "JOINED"
        or not row["joined_on"]
        or not row["joining_confirmed_at_utc"]
    ):
        raise AtsError("Only a confirmed joining date can be corrected.", 409)
    return dict(row)


def financial_context(conn, link_id):
    onboarding_store.require(conn)
    result = {}
    for table, query in {
        "accounts": "SELECT * FROM payment_obligations WHERE jd_candidate_id=:id ORDER BY id",
        "terms": "SELECT t.* FROM payment_terms t JOIN payment_obligations o "
        "ON o.id=t.obligation_id WHERE o.jd_candidate_id=:id ORDER BY t.id",
        "receipts": "SELECT t.* FROM payment_transactions t JOIN payment_obligations o "
        "ON o.id=t.obligation_id WHERE o.jd_candidate_id=:id ORDER BY t.id",
    }.items():
        result[table] = [dict(r) for r in conn.execute(text(query), {"id": link_id}).mappings()]
    return result


def conflicts(finance, proposed):
    result = []
    for account in finance["accounts"]:
        terms = [r for r in finance["terms"] if r["obligation_id"] == account["id"]]
        latest = max(terms, key=lambda r: r["revision"], default=None)
        if latest and latest["due_on"] and latest["due_on"] < proposed:
            result.append(
                f"{account['payer']}: agreed due date {latest['due_on']} precedes joining. "
                "The agreed date will be preserved; review payment terms separately."
            )
        if any(
            r["obligation_id"] == account["id"] and r["payment_on"] < proposed
            for r in finance["receipts"]
        ):
            result.append(
                f"{account['payer']}: a historical payment predates joining. "
                "Original payments and receipts will be preserved."
            )
    return result


def check_date(link, proposed):
    today = unified.office_today()
    selected = date.fromisoformat(link["selected_on"])
    if not selected <= proposed <= today:
        raise AtsError("Joining date must be on or after selection and not in the future.")
    if link["eligibility_released_at_utc"]:
        released = date.fromisoformat(link["eligibility_released_at_utc"][:10])
        if proposed > released:
            raise AtsError("Joining date cannot follow the recorded reactivation.")


def context(conn, job_id, candidate_id, proposed=None):
    link = member(conn, job_id, candidate_id)
    proposed = proposed or date.fromisoformat(link["joined_on"])
    check_date(link, proposed)
    finance = financial_context(conn, link["id"])
    return {
        "ready": store.installed(conn),
        "job_id": job_id,
        "candidate_id": candidate_id,
        "jd_candidate_id": link["id"],
        "candidate_name": link["candidate_name"],
        "job_title": link["job_title"],
        "joined_on": link["joined_on"],
        "selected_on": link["selected_on"],
        "today": unified.office_today().isoformat(),
        "expected_financial_context": receipts.digest("joining-date-finance", finance),
        "conflicts": conflicts(finance, proposed.isoformat()),
        "invoice_eligibility_on": (proposed + timedelta(days=30)).isoformat(),
        "follow_up_on": (proposed + timedelta(days=15)).isoformat(),
        "reactivated": bool(link["eligibility_released_at_utc"]),
    }


def preview(engine, job_id, candidate_id, proposed=None):
    with engine.connect() as conn:
        return context(conn, job_id, candidate_id, proposed)


def correct(engine, job_id, candidate_id, data, role):
    facts = [job_id, candidate_id, data.model_dump(mode="json")]
    with transaction(engine) as conn:
        store.require(conn)
        # Serialize the canonical membership and all existing financial parents.
        conn.execute(
            text("SELECT id FROM jd_candidates WHERE job_id=:j AND candidate_id=:c FOR UPDATE"),
            {"j": job_id, "c": candidate_id},
        ).all()
        link = member(conn, job_id, candidate_id)
        conn.execute(
            text(
                "SELECT id FROM payment_obligations WHERE jd_candidate_id=:id "
                "ORDER BY id FOR UPDATE"
            ),
            {"id": link["id"]},
        ).all()
        if receipts.replay(conn, "joining-date-correction", facts) is not None:
            return context(conn, job_id, candidate_id)
        check_date(link, data.joined_on)
        current = context(conn, job_id, candidate_id, data.joined_on)
        if link["joined_on"] != data.expected_joined_on.isoformat():
            raise AtsError("Joining date has changed. Reload before correcting it.", 409)
        if current["expected_financial_context"] != data.expected_financial_context:
            raise AtsError("Payment records have changed. Reload and review them first.", 409)
        if current["conflicts"] and not data.conflicts_reviewed:
            raise AtsError("Review and acknowledge the financial date conflicts first.", 409)
        if data.joined_on.isoformat() == link["joined_on"]:
            return current
        if link["eligibility_released_at_utc"] and role not in {
            "SUPERVISOR_TOKEN",
            "OFFICE_LAN",
            "LOCAL_DEVELOPMENT",
        }:
            raise AtsError("Supervisor authorization is required for a reactivated placement.", 403)
        action_role = "SUPERVISOR_TOKEN" if link["eligibility_released_at_utc"] else role
        fingerprint = receipts.digest("joining-date-correction", facts)
        payload = {
            "idempotency_key": str(data.idempotency_key),
            "request_fingerprint": fingerprint,
            "resource_id": link["id"],
            "actor_name": data.actor_name,
            "actor_role": action_role,
            "access_policy": role,
            "actor_verification_status": "SELF_DECLARED_UNVERIFIED",
            "reason": data.reason,
            "conflicts_reviewed": current["conflicts"],
        }
        conn.execute(
            text(
                "INSERT INTO recruitment_events(job_id,candidate_id,jd_candidate_id,"
                "event_type,from_stage,to_stage,before_json,after_json,payload_json,"
                "actor_name,created_at) "
                "VALUES(:j,:c,:id,'JOINING_DATE_CORRECTED','JOINED','JOINED',:before,:after,:payload,"
                ":actor,:at)"
            ),
            {
                "j": job_id,
                "c": candidate_id,
                "id": link["id"],
                "before": json.dumps({"joined_on": link["joined_on"]}),
                "after": json.dumps({"joined_on": data.joined_on.isoformat()}),
                "payload": json.dumps(payload),
                "actor": data.actor_name,
                "at": utc_now(),
            },
        )
        conn.execute(
            text(
                "UPDATE jd_candidates SET joined_on=:date,action_actor_name=:actor,"
                "action_actor_role=:role,action_request_key=:key,action_request_fingerprint=:hash "
                "WHERE id=:id"
            ),
            {
                "date": data.joined_on.isoformat(),
                "actor": data.actor_name,
                "role": action_role,
                "key": str(data.idempotency_key),
                "hash": fingerprint,
                "id": link["id"],
            },
        )
        return context(conn, job_id, candidate_id)
