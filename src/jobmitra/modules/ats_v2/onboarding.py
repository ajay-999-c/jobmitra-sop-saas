"""Selected-candidate activities reuse canonical outcomes and immutable audit facts."""

import json
import re
from html.parser import HTMLParser
from pathlib import Path
from typing import Literal
from uuid import UUID, uuid5

from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import text

from . import mou_documents, onboarding_store, request_receipts, unified
from .common import AtsError, one
from .database import transaction

REASONS = (
    "Document verification failed",
    "Candidate declined the offer",
    "Candidate did not join",
    "Candidate joined another company",
    "Company withdrew the offer",
    "Other",
)

DOCUMENTS = json.loads(
    Path(__file__).with_name("onboarding_documents.json").read_text(encoding="utf-8")
)


def check_document_list(html):
    class ListText(HTMLParser):
        def __init__(self):
            super().__init__(convert_charrefs=True)
            self.current, self.items, self.all_text = None, [], []

        def handle_starttag(self, tag, attrs):
            if tag == "li":
                self.current = []

        def handle_data(self, data):
            self.all_text.append(data)
            if self.current is not None:
                self.current.append(data)

        def handle_endtag(self, tag):
            if tag == "li" and self.current is not None:
                value = " ".join("".join(self.current).split())
                self.items.append(re.sub(r"^\d+\.\s*", "", value))
                self.current = None

    parser = ListText()
    parser.feed(html)
    expected = [d[1] + (" — If applicable" if d[2] else "") for d in DOCUMENTS]
    visible = " ".join(" ".join(parser.all_text).split())
    if parser.items != expected or any(d[0] not in visible for d in DOCUMENTS):
        raise AtsError("Use the complete approved 13-document request list.")


class Action(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    idempotency_key: UUID
    expected_context: str = Field(pattern=r"^[a-f0-9]{64}$")
    action: Literal["STEP", "NOT_JOINED"]
    step: int = Field(default=0, ge=0, le=3)
    reason: str = Field(default="", max_length=100)
    explanation: str = Field(default="", max_length=1000)
    note: str = Field(default="", max_length=3000)
    confirmed: Literal[True]

    @model_validator(mode="after")
    def closure(self):
        if self.action == "NOT_JOINED" and (
            self.reason not in REASONS or (self.reason == "Other" and not self.explanation)
        ):
            raise ValueError("Choose a Not Joined reason and explain Other.")
        return self


def state(engine, job_id, candidate_id):
    from jobmitra.modules.email_studio.gmail_history import history

    with engine.connect() as conn:
        ctx = mou_documents.facts(conn, job_id, candidate_id)
        job = one(conn, "job_descriptions", job_id)
        link = one(conn, "jd_candidates", ctx["jd_candidate_id"])
        company = conn.execute(
            text("SELECT company_name FROM companies WHERE id=:id"), {"id": job["company_id"]}
        ).scalar_one()
        emails = [e for e in history(conn, candidate_id) if e["jd_candidate_id"] == link["id"]]
        events = [
            json.loads(row[0])
            for row in conn.execute(
                text(
                    "SELECT payload_json FROM recruitment_events WHERE jd_candidate_id=:id AND "
                    "event_type='ONBOARDING_STEP_OPENED' ORDER BY id DESC"
                ),
                {"id": link["id"]},
            )
        ]

        def done(templates):
            return any(
                e["status"] == "Accepted by Gmail" and e["template_id"] in templates for e in emails
            )

        completed = [
            done({"selected"}),
            done({"document_request"}),
            done({"offer_letter", "mou"}),
            link["selection_outcome"] == "JOINED_CONFIRMED",
        ]
        return {
            **ctx,
            "company_name": company,
            "job_status": job["status"],
            "location": job.get("location") or "",
            "selection_outcome": link["selection_outcome"],
            "selected_on": link["selected_on"],
            "joined_on": link["joined_on"],
            "closure_reason": link["outcome_reason"],
            "active": job["status"] == "ACTIVE" and link["selection_outcome"] == "PENDING_JOINING",
            "step": events[0]["step"]
            if events
            else next((i for i, x in enumerate(completed) if not x), 3),
            "completed": completed,
            "migration_ready": onboarding_store.installed(conn),
            "today": unified.office_today().isoformat(),
            "workflow_version": job["workflow_version"],
        }


def act(engine, job_id, candidate_id, data, role):
    scope, payload = (
        "onboarding",
        {"job_id": job_id, "candidate_id": candidate_id, **data.model_dump(mode="json")},
    )
    with transaction(engine) as conn:
        previous = request_receipts.replay(conn, scope, payload)
        if previous:
            return {"recorded": True}
        ctx = mou_documents.validate_context(conn, job_id, candidate_id, data.expected_context)
        if data.action == "NOT_JOINED":
            reason = data.reason + (": " + data.explanation if data.explanation else "")
            if data.note:
                reason += " | Internal note: " + data.note
            unified.outcome(
                conn,
                job_id,
                ctx["jd_candidate_id"],
                unified.Action(
                    action="NOT_JOINED",
                    actor_name=role,
                    idempotency_key=uuid5(data.idempotency_key, "outcome"),
                    effective_on=unified.office_today(),
                    reason=reason,
                ),
                role,
            )
        conn.execute(
            text(
                "INSERT INTO recruitment_events(candidate_id,job_id,jd_candidate_id,"
                "event_type,payload_json) VALUES(:c,:j,:l,:kind,:payload)"
            ),
            {
                "c": candidate_id,
                "j": job_id,
                "l": ctx["jd_candidate_id"],
                "kind": "ONBOARDING_CLOSED"
                if data.action == "NOT_JOINED"
                else "ONBOARDING_STEP_OPENED",
                "payload": json.dumps(
                    {
                        **data.model_dump(mode="json", exclude={"idempotency_key"}),
                        "request_reference": str(data.idempotency_key),
                        "actor_context": role,
                    }
                ),
            },
        )
        request_receipts.record(
            conn, scope, payload, ctx["jd_candidate_id"], candidate_id=candidate_id, job_id=job_id
        )
    return {"recorded": True}
