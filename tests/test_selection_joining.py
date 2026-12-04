"""Server-dated outcomes use isolated records; never office data."""

from uuid import uuid4

import test_direct_movement as fixtures
from sqlalchemy import text

from jobmitra.modules.ats_v2 import direct_movement, jobs, unified

pytest_plugins = ["test_v12_creation_failures"]
data_for, progress, store, v2 = fixtures.data_for, fixtures.progress, fixtures.store, fixtures.v2


def test_selection_and_explicit_joining_default_to_server_date_without_duplicate_facts(progress):
    engine, jid, lid, _ = progress
    selected = direct_movement.move(engine, jid, lid, data_for(progress, "SELECTED"), "OFFICE_LAN")
    assert selected["stage_code"] == "SELECTED"
    assert selected["selected_on"] == unified.office_today().isoformat()
    assert selected["selected_at_utc"] and selected["joined_on"] is None
    action = unified.Action(
        action="JOIN",
        effective_on=unified.office_today(),
        actor_name="Isolated employee declaration",
        idempotency_key=uuid4(),
        confirmation_evidence="Candidate confirmed actual joining",
    )
    joined = unified.outcome(engine, jid, lid, action, "OFFICE_LAN")
    assert joined["joined_on"] == unified.office_today().isoformat()
    assert joined["stage_code"] == "JOINED"
    before = jobs.history(engine, jd_candidate_id=lid)
    assert (
        unified.outcome(engine, jid, lid, action, "OFFICE_LAN")["joined_on"] == joined["joined_on"]
    )
    assert jobs.history(engine, jd_candidate_id=lid) == before
    with engine.connect() as conn:
        assert (
            conn.scalar(
                text("SELECT count(*) FROM candidate_activities WHERE job_id=:j"), {"j": jid}
            )
            == 0
        )
        assert (
            conn.scalar(
                text(
                    "SELECT count(*) FROM recruitment_events WHERE jd_candidate_id=:l "
                    "AND event_type='JOINING_CONFIRMED'"
                ),
                {"l": lid},
            )
            == 1
        )


def test_direct_without_company_rounds_stays_selected_until_join_confirmation(progress):
    engine, jid, lid, _ = progress
    with engine.connect() as conn:
        original = jobs.workflow(conn, jid)
    from jobmitra.modules.ats_v2.schemas import WorkflowInput

    jobs.save_workflow(
        engine,
        jid,
        WorkflowInput(
            workflow_mode="DIRECT",
            workflow_version=original["workflow_version"],
            rounds=[
                {
                    "id": r["id"],
                    "round_name": r["round_name"],
                    "mode": r["mode"],
                    "is_active": False,
                }
                for r in original["rounds"]
            ],
        ),
    )
    selected = direct_movement.move(
        engine, jid, lid, data_for(progress, "SELECTED"), "LOCAL_DEVELOPMENT"
    )
    assert selected["stage_code"] == "SELECTED" and selected["joined_on"] is None
    assert all(
        not d["requires_selection_date"]
        for d in direct_movement.choices(engine, jid, lid)["destinations"]
    )
