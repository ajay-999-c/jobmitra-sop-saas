"""Round metadata uses existing immutable configuration events on synthetic stores."""

from sqlalchemy import event, text
from test_gmail_live import fixture_store as store_fixture
from test_unified_v12 import store, v2  # noqa: F401
from test_v12_postgres_backend import pg_store  # noqa: F401

from jobmitra.modules.ats_v2 import jobs, unified
from jobmitra.modules.ats_v2.companies import CompanyGateway
from jobmitra.modules.ats_v2.schemas import JobCreate, WorkflowInput

fixture_store = store_fixture


def test_internal_description_round_identity_and_older_client_compatibility(fixture_store):
    engine, company, _, candidate, *_ = fixture_store
    job = jobs.create_job(
        engine,
        JobCreate(
            company_id=company,
            title="Synthetic metadata JD",
            status="ACTIVE",
            target_date=unified.office_today(),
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
                    "round_name": "Interview Round 1",
                    "short_description": "INTERNAL ONLY: department assessment",
                },
                {"round_name": "Custom HR Interview"},
            ],
        ),
    )
    queries = []

    def count(*_):
        queries.append(1)

    event.listen(engine, "before_cursor_execute", count)
    try:
        with engine.connect() as conn:
            jobs.batch_requirements(conn, job["id"])
        assert len(queries) == (3 if engine.dialect.name == "postgresql" else 4)
    finally:
        event.remove(engine, "before_cursor_execute", count)
    first, second = flow["rounds"]
    assert first["short_description"] == "INTERNAL ONLY: department assessment"
    with engine.connect() as conn:
        assert (
            jobs.batch_requirements(conn, job["id"])[0]["workflow"]["rounds"][0][
                "short_description"
            ]
            == first["short_description"]
        )
    flow = jobs.save_workflow(
        engine,
        job["id"],
        WorkflowInput(
            workflow_mode="CONFIGURED",
            workflow_version=1,
            rounds=[
                {"id": second["id"], "round_name": "Custom HR Interview"},
                {"id": first["id"], "round_name": "Renamed L1 Interview"},
            ],
        ),
    )
    assert (
        flow["rounds"][1]["id"] == first["id"]
        and flow["rounds"][1]["short_description"] == first["short_description"]
    )
    jobs.attach_contact(engine, job["id"], candidate)
    ctx = unified.email_context(engine, candidate, job["id"], "COMPANY")
    assert "INTERNAL ONLY" not in str(ctx) and "short_description" not in str(ctx)
    flow = jobs.save_workflow(
        engine,
        job["id"],
        WorkflowInput(
            workflow_mode="CONFIGURED",
            workflow_version=2,
            rounds=[
                {"id": r["id"], "round_name": r["round_name"], "short_description": ""}
                for r in flow["rounds"]
            ],
        ),
    )
    assert all(r["short_description"] == "" for r in flow["rounds"])
    with engine.connect() as conn:
        assert (
            conn.execute(
                text(
                    "SELECT count(*) FROM recruitment_events WHERE job_id=:j "
                    "AND event_type='ROUND_INTERNAL_DETAILS_UPDATED'"
                ),
                {"j": job["id"]},
            ).scalar()
            == 2
        )
