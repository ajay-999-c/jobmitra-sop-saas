"""Allowlisted external interview context, distinct from internal round metadata."""

import hashlib
import json
from datetime import UTC, datetime
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text

from .common import AtsError, one
from .schemas import RoundKey, Stage

INVITATIONS = frozenset(
    {"custom_round", "interview_scheduled", "technical_interview", "final_completed", "f2f_company"}
)


def iso(value):
    try:
        result = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return result if result.tzinfo else None
    except (ValueError, TypeError):
        return None


def communication(conn, candidate_id, job_id, stage=None, round_id=None):
    from .jobs import reached_context

    job = one(conn, "job_descriptions", job_id)
    row = (
        conn.execute(
            text("SELECT * FROM jd_candidates WHERE job_id=:j AND candidate_id=:c"),
            {"j": job_id, "c": candidate_id},
        )
        .mappings()
        .one_or_none()
    )
    if row is None:
        raise AtsError("Choose a canonical candidate membership in this JD.", 409)
    link = dict(row)
    target = reached_context(conn, job, link, stage, round_id)
    rounds = list(
        conn.execute(
            text(
                "SELECT id,round_name,mode,is_active FROM jd_interview_rounds "
                "WHERE job_id=:j ORDER BY display_order,id"
            ),
            {"j": job_id},
        ).mappings()
    )
    selected = next((dict(r) for r in rounds if r["id"] == target["round_id"]), {})
    progressed = False
    declared_attendance = False
    rejected_here = False
    for before, after, payload in conn.execute(
        text(
            "SELECT before_json,after_json,payload_json FROM recruitment_events "
            "WHERE jd_candidate_id=:id ORDER BY id"
        ),
        {"id": link["id"]},
    ):
        old, new, p = (
            json.loads(before or "{}"),
            json.loads(after or "{}"),
            json.loads(payload or "{}"),
        )
        declaration = p.get("communication") or {}
        if (
            p.get("email_reference")
            and declaration.get("selected_stage") == "ROUND"
            and declaration.get("round_id") == target["round_id"]
            and declaration.get("intent") == "COMPLETED"
            and declaration.get("attendance_confirmed") is True
        ):
            declared_attendance = True
        old_stage = old.get("stage_code") or p.get("from_stage")
        old_round = old.get("round_id") or p.get("from_round_id")
        new_stage = new.get("stage_code") or p.get("to_stage")
        new_round = new.get("round_id") or p.get("to_round_id")
        if (
            target["stage_code"] == "ROUND"
            and old_stage == "ROUND"
            and old_round == target["round_id"]
            and new_stage == "NOT_SELECTED"
        ):
            rejected_here = True
        if (
            target["stage_code"] == "ROUND"
            and old_stage == "ROUND"
            and old_round == target["round_id"]
            and new_stage in {"ROUND", "SELECTED", "JOINED"}
            and (new_stage, new_round) != ("ROUND", target["round_id"])
        ):
            progressed = True
    activities = []
    if selected:
        for row in conn.execute(
            text(
                "SELECT id,status,due_at,occurred_at,details_json FROM candidate_activities "
                "WHERE candidate_id=:c AND job_id=:j "
                "AND activity_type='INTERVIEW' ORDER BY created_at,id"
            ),
            {"c": candidate_id, "j": job_id},
        ).mappings():
            details = json.loads(row["details_json"])
            if details.get("round_id") == target["round_id"]:
                activities.append({**dict(row), "details": details})
    last = activities[-1] if activities else {}
    details = last.get("details", {})
    attended = declared_attendance or any(
        a["status"] == "DONE"
        and a["details"].get("attendance_confirmed") is True
        and iso(a["occurred_at"])
        and iso(a["occurred_at"]) <= datetime.now(UTC)
        for a in activities
    )
    schedule = (
        iso(details.get("scheduledAt") or last.get("due_at"))
        if last.get("status") != "CANCELLED"
        else None
    )
    local = schedule.astimezone(ZoneInfo("Asia/Kolkata")) if schedule else None
    mode = {"FACE_TO_FACE": "In person", "VIDEO": "Online", "PHONE": "Telephone"}.get(
        details.get("mode"), ""
    )
    location = str(details.get("location") or "")
    meeting = (
        str(
            details.get("meeting_link")
            or (location if location.startswith(("https://", "http://")) else "")
        )
        if mode == "Online"
        else ""
    )
    fields = {
        "interviewDate": local.strftime("%Y-%m-%d") if local else "",
        "interviewTime": local.strftime("%H:%M") if local else "",
        "interviewMode": mode,
        "meetingLink": meeting,
        "meetingId": str(details.get("meeting_id") or "") if mode == "Online" else "",
        "passcode": str(details.get("passcode") or "") if mode == "Online" else "",
        "venue": str(details.get("venue") or location) if mode == "In person" else "",
        "callingInstructions": str(details.get("calling_instructions") or location)
        if mode == "Telephone"
        else "",
        "interviewerName": str(details.get("interviewer_name") or ""),
        "interviewerPosition": str(
            details.get("interviewer_position") or details.get("interviewer") or ""
        ),
    }
    complete = attended or progressed
    scheduled = bool(
        local
        and mode
        and (mode != "Online" or fields["meetingLink"] or fields["meetingId"])
        and (mode != "In person" or fields["venue"])
    )
    status = (
        "COMPLETED"
        if attended
        else "STAGE_COMPLETE_UNCONFIRMED"
        if progressed
        else "RESCHEDULED"
        if scheduled and (details.get("kind") == "INTERVIEW_RESCHEDULED" or len(activities) > 1)
        else "SCHEDULED"
        if scheduled
        else "PENDING"
    )
    if target["stage_code"] != "ROUND":
        status = target["stage_code"]
    elif rejected_here and not progressed:
        status = "NOT_SELECTED"
    result = {
        "selected_stage": target["stage_code"],
        "selected_round_id": target["round_id"],
        "round_name": selected.get("round_name") or "",
        "interview_status": status,
        "round_completed": complete,
        "attendance_confirmed": bool(attended),
        "schedule_confirmed": scheduled and not complete and status in {"SCHEDULED", "RESCHEDULED"},
        "external_interview": fields,
        "recommended_template": "not_selected"
        if status == "NOT_SELECTED"
        else "custom_round"
        if selected
        else {
            "SELECTED": "selected",
            "JOINED": "joined",
            "NOT_SELECTED": "not_selected",
            "COMPANY_SUBMISSION": "candidate_submission",
        }.get(target["stage_code"], "jobmitra_screening"),
    }
    proof = {
        **result,
        "current_stage": link["stage_code"],
        "current_round_id": link["round_id"],
        "selection_outcome": link.get("selection_outcome"),
        "activities": [(a["id"], a["status"], a["occurred_at"], a["details"]) for a in activities],
    }
    result["communication_context"] = hashlib.sha256(
        json.dumps(proof, sort_keys=True, default=str).encode()
    ).hexdigest()
    return result


class Communication(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    selected_stage: Stage
    round_id: RoundKey | None = None
    context_hash: str = Field(min_length=64, max_length=64)
    round_name: str = Field(default="", max_length=110)
    intent: str = Field(pattern="^(PENDING|SCHEDULED|RESCHEDULED|COMPLETED|STAGE_UPDATE)$")
    date: str = Field(default="", max_length=10)
    time: str = Field(default="", max_length=5)
    mode: str = Field(default="", pattern="^(|Online|In person|Telephone)$")
    meeting_link: str = Field(default="", max_length=1000)
    meeting_id: str = Field(default="", max_length=120)
    passcode: str = Field(default="", max_length=120)
    venue: str = Field(default="", max_length=500)
    calling_instructions: str = Field(default="", max_length=500)
    interviewer_name: str = Field(default="", max_length=130)
    interviewer_position: str = Field(default="", max_length=130)
    schedule_confirmed: bool = False
    attendance_confirmed: bool = False


def validate_communication(conn, data):
    value = data.communication
    if value is None:
        return
    if not data.job_id:
        raise AtsError("Interview communication requires the explicitly selected JD.")
    facts = communication(
        conn, data.candidate_id, data.job_id, value.selected_stage, value.round_id
    )
    if value.context_hash != facts["communication_context"]:
        raise AtsError("The selected stage or interview facts changed. Reopen the JD email.", 409)
    if (
        value.round_id
        and value.round_name != facts["round_name"]
        and data.template_id in INVITATIONS | {"round1_completed", "round2_completed"}
    ):
        raise AtsError("Use the configured name for the selected interview round.", 409)
    if value.intent in {"COMPLETED", "STAGE_UPDATE"}:
        if any(
            (
                value.date,
                value.time,
                value.mode,
                value.meeting_link,
                value.meeting_id,
                value.passcode,
                value.venue,
                value.calling_instructions,
                value.interviewer_name,
                value.interviewer_position,
            )
        ):
            raise AtsError("Completion drafts cannot include upcoming interview details.")
        if not facts["round_completed"] and not value.attendance_confirmed:
            raise AtsError("Confirm actual attendance or use the pending interview draft.")
        if value.intent == "COMPLETED" and not (
            facts["attendance_confirmed"] or value.attendance_confirmed
        ):
            raise AtsError("Actual interview attendance must be explicitly confirmed.")
    elif data.template_id in INVITATIONS:
        if value.intent not in {"SCHEDULED", "RESCHEDULED"} or not value.schedule_confirmed:
            raise AtsError("Confirm the interview schedule before sending this invitation.")
        try:
            datetime.strptime(value.date + " " + value.time, "%Y-%m-%d %H:%M")
        except ValueError:
            raise AtsError("Enter a valid confirmed interview date and time.") from None
        if not value.round_name or not value.mode:
            raise AtsError("Complete the interview round name and mode.")
        if value.mode == "In person" and not value.venue:
            raise AtsError("Enter the confirmed interview venue.")
        if value.mode == "Online" and not (value.meeting_link or value.meeting_id):
            raise AtsError("Enter the confirmed meeting link or ID.")
        if value.meeting_link:
            url = urlsplit(value.meeting_link)
            if (
                url.scheme not in {"http", "https"}
                or not url.hostname
                or url.username
                or url.password
                or any(ord(c) < 32 for c in value.meeting_link)
            ):
                raise AtsError("Use a valid HTTP or HTTPS meeting link.")
