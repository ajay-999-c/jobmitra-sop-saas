"""Selected-round communication facts on synthetic PostgreSQL/SQLite only."""

import json
from datetime import UTC, datetime, timedelta
from unittest.mock import patch
from uuid import uuid4

import pytest
from sqlalchemy import text
from test_gmail_live import fixture_store as fixture_store_fixture
from test_gmail_live import live as live_fixture
from test_gmail_live import settings as settings_fixture
from test_unified_v12 import store, v2  # noqa: F401
from test_v12_postgres_backend import pg_store  # noqa: F401

from jobmitra.modules.ats_v2 import direct_movement, jobs, unified
from jobmitra.modules.ats_v2.common import AtsError
from jobmitra.modules.ats_v2.companies import CompanyGateway
from jobmitra.modules.ats_v2.database import transaction
from jobmitra.modules.ats_v2.interview_context import Communication
from jobmitra.modules.ats_v2.schemas import JobCreate, MoveInput, WorkflowInput
from jobmitra.modules.email_studio import gmail_history as audit
from jobmitra.modules.email_studio import gmail_recipients as delivery
from jobmitra.modules.email_studio import gmail_service as gmail

fixture_store = fixture_store_fixture
live = live_fixture
settings = settings_fixture


@pytest.fixture
def interview(fixture_store):
    engine, company, _, candidate, *_ = fixture_store
    job = jobs.create_job(
        engine,
        JobCreate(
            company_id=company,
            title="Synthetic Interview Role",
            target_date=unified.office_today(),
            status="ACTIVE",
            location="Test City",
        ),
        CompanyGateway(engine),
    )
    flow = jobs.save_workflow(
        engine,
        job["id"],
        WorkflowInput(
            workflow_mode="CONFIGURED",
            workflow_version=0,
            rounds=[
                {
                    "round_name": "L1 Interview",
                    "short_description": "PRIVATE ROUND DESCRIPTION SENTINEL",
                },
                {"round_name": "HR Interview"},
            ],
        ),
    )
    link = jobs.attach_contact(engine, job["id"], candidate)
    for stage in ["SCREENING", "COMPANY_SUBMISSION"]:
        jobs.move_candidate(engine, job["id"], link["id"], MoveInput(stage_code=stage))
    jobs.move_candidate(
        engine,
        job["id"],
        link["id"],
        MoveInput(stage_code="ROUND", round_id=flow["rounds"][0]["id"]),
    )
    return engine, company, candidate, job["id"], link["id"], flow["rounds"]


def context(fixture, which=0):
    e, _, c, j, _, rounds = fixture
    return unified.email_context(
        e, c, j, "CANDIDATE", selected_stage="ROUND", selected_round_id=rounds[which]["id"]
    )


def activity(fixture, kind="INTERVIEW_SCHEDULED", mode="VIDEO", completed=False, **extra):
    e, _, c, j, _, rounds = fixture
    details = {
        "kind": kind,
        "round_id": rounds[0]["id"],
        "scheduledAt": "2030-01-01T04:30:00Z",
        "mode": mode,
        "location": "https://meet.example.test/confirmed" if mode == "VIDEO" else "Test Office",
        "interviewer_name": "Synthetic Interviewer",
        "interviewer_position": "Department Head",
        "internal_notes": "CONFIDENTIAL FEEDBACK SENTINEL",
        **extra,
    }
    with transaction(e) as conn:
        conn.execute(
            text(
                "INSERT INTO candidate_activities(candidate_id,job_id,activity_type,status,"
                "due_at,occurred_at,notes,details_json) "
                "VALUES(:c,:j,'INTERVIEW',:s,:due,:at,'INTERNAL NOTES',:d)"
            ),
            {
                "c": c,
                "j": j,
                "s": "DONE" if completed else "OPEN",
                "due": details["scheduledAt"],
                "at": (datetime.now(UTC) - timedelta(hours=1)).isoformat() if completed else None,
                "d": json.dumps(details),
            },
        )


def test_pending_scheduled_rescheduled_and_optional_interviewer_allowlist(interview):
    pending = context(interview)
    assert pending["interview_status"] == "PENDING" and not pending["schedule_confirmed"]
    assert pending["external_interview"]["interviewerName"] == ""
    activity(interview)
    scheduled = context(interview)
    assert scheduled["interview_status"] == "SCHEDULED" and scheduled["schedule_confirmed"]
    assert scheduled["external_interview"]["interviewTime"] == "10:00"
    assert scheduled["external_interview"]["interviewerName"] == "Synthetic Interviewer"
    assert "SENTINEL" not in json.dumps(scheduled) and "short_description" not in str(scheduled)
    activity(interview, kind="INTERVIEW_RESCHEDULED")
    assert context(interview)["interview_status"] == "RESCHEDULED"


def test_direct_stage_moves_are_not_attendance_and_historical_round_remains_selected(interview):
    e, _, _, j, link_id, rounds = interview
    direct_movement.move(
        e,
        j,
        link_id,
        direct_movement.DirectMove(
            idempotency_key=uuid4(),
            destination_stage="ROUND",
            destination_round_id=rounds[1]["id"],
            expected_stage="ROUND",
            expected_round_id=rounds[0]["id"],
            workflow_version=1,
        ),
        "OPERATOR_TOKEN",
    )
    historical = context(interview)
    assert historical["stage"] == "ROUND" and historical["round_id"] == rounds[0]["id"]
    assert historical["current_round_id"] == rounds[1]["id"]
    assert historical["interview_status"] == "STAGE_COMPLETE_UNCONFIRMED"
    assert historical["round_completed"] and not historical["attendance_confirmed"]
    assert context(interview, 1)["interview_status"] == "PENDING"


def test_only_explicit_attendance_confirmation_can_claim_genuine_completion(interview):
    activity(interview, completed=True)
    assert context(interview)["interview_status"] != "COMPLETED"
    activity(interview, kind="INTERVIEW_COMPLETED", completed=True, attendance_confirmed=True)
    actual = context(interview)
    assert actual["interview_status"] == "COMPLETED" and actual["attendance_confirmed"]
    assert actual["recommended_template"] == "custom_round"


def test_send_review_binds_selected_round_status_and_declared_attendance_without_moving_stages(
    interview, live
):
    e, company, c, j, link_id, rounds = interview
    jobs.move_candidate(e, j, link_id, MoveInput(stage_code="ROUND", round_id=rounds[1]["id"]))
    facts = context(interview)
    with e.connect() as conn:
        recipient = delivery.snapshot(conn, live, c, j)
        email = conn.execute(
            text("SELECT email FROM candidates WHERE id=:c"), {"c": c}
        ).scalar_one()
        before = conn.execute(
            text("SELECT * FROM jd_candidates WHERE id=:link_id"), {"link_id": link_id}
        ).one()
    comm = Communication(
        selected_stage="ROUND",
        round_id=rounds[0]["id"],
        context_hash=facts["communication_context"],
        round_name="L1 Interview",
        intent="COMPLETED",
    )
    data = audit.SendInput(
        reference=uuid4(),
        candidate_id=c,
        job_id=j,
        company_id=company,
        template_id="custom_round",
        intended_recipient=email,
        actual_recipient=email,
        subject="Synthetic completion",
        html="<p>Synthetic completion</p>",
        plain="Synthetic completion",
        recipients=[{"source": "candidate", "email": email, "name": facts["candidate_name"]}],
        draft_context=recipient["draft_context"],
        context_fields={
            "candidate_name": facts["candidate_name"],
            "company_name": facts["company_name"],
            "job_title": facts["job_title"],
        },
        communication=comm,
    )
    with pytest.raises(AtsError, match="attendance"):
        audit.review(e, live, data)
    data = data.model_copy(
        update={"communication": comm.model_copy(update={"attendance_confirmed": True})}
    )
    reviewed = audit.review(e, live, data)
    data = data.model_copy(
        update={"review_digest": reviewed["review_digest"], "acknowledge_recipient_risk": True}
    )
    with patch.object(
        gmail, "send", return_value={"message_id": "mock-stage-aware", "thread_id": None}
    ) as send:
        result = audit.dispatch(e, live, data)
        assert result["communication"]["round_id"] == rounds[0]["id"]
        assert result["communication"]["attendance_confirmed"] is True
        assert audit.dispatch(e, live, data)["gmail_message_id"] == "mock-stage-aware"
        send.assert_called_once()
    with e.connect() as conn:
        assert (
            conn.execute(
                text("SELECT * FROM jd_candidates WHERE id=:link_id"), {"link_id": link_id}
            ).one()
            == before
        )
    assert context(interview)["interview_status"] == "COMPLETED"


def test_stale_schedule_or_wrong_round_blocks_review(interview, live):
    e, _, c, j, _, rounds = interview
    facts = context(interview)
    from types import SimpleNamespace

    from jobmitra.modules.ats_v2.interview_context import validate_communication

    data = SimpleNamespace(
        candidate_id=c,
        job_id=j,
        template_id="custom_round",
        communication=Communication(
            selected_stage="ROUND",
            round_id=rounds[0]["id"],
            context_hash=facts["communication_context"],
            round_name="L1 Interview",
            intent="PENDING",
        ),
    )
    with e.connect() as conn, pytest.raises(AtsError, match="schedule"):
        validate_communication(conn, data)
    activity(interview)
    with e.connect() as conn, pytest.raises(AtsError, match="changed"):
        validate_communication(conn, data)


def test_rejected_at_selected_round_defaults_to_application_update(interview):
    e, _, _, job_id, link_id, _ = interview
    activity(interview)
    jobs.move_candidate(e, job_id, link_id, MoveInput(stage_code="NOT_SELECTED"))
    rejected = context(interview)
    assert rejected["interview_status"] == "NOT_SELECTED"
    assert rejected["recommended_template"] == "not_selected"
    assert not rejected["schedule_confirmed"]


@pytest.mark.parametrize("outcome", ["SELECTED", "JOINED"])
def test_hiring_outcomes_preserve_their_existing_default_templates(interview, outcome):
    e, _, candidate, job_id, link_id, rounds = interview
    jobs.move_candidate(e, job_id, link_id, MoveInput(stage_code="ROUND", round_id=rounds[1]["id"]))
    unified.outcome(
        e,
        job_id,
        link_id,
        unified.Action(
            action="SELECT",
            idempotency_key=uuid4(),
            actor_name="Synthetic test actor",
            effective_on=unified.office_today(),
        ),
        "OPERATOR_TOKEN",
    )
    if outcome == "JOINED":
        unified.outcome(
            e,
            job_id,
            link_id,
            unified.Action(
                action="JOIN",
                idempotency_key=uuid4(),
                actor_name="Synthetic test actor",
                effective_on=unified.office_today(),
                confirmation_evidence="Synthetic confirmed joining",
            ),
            "OPERATOR_TOKEN",
        )
    facts = unified.email_context(e, candidate, job_id, "CANDIDATE")
    assert facts["recommended_template"] == outcome.lower()
    assert facts["stage"] == outcome
