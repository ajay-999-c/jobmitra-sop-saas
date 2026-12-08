"""Canonical PostgreSQL date corrections, never against office records."""

import json
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from unittest.mock import patch
from uuid import uuid4

import pytest
import test_v12_postgres_backend as fixtures
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from test_onboarding_schema import install
from test_payments import call, receipt, terms

from jobmitra.modules.ats_v2 import direct_movement, jobs, joining_dates, payments, unified
from jobmitra.modules.ats_v2 import joining_date_store as extension
from jobmitra.modules.ats_v2.common import AtsError
from jobmitra.modules.ats_v2.companies import CompanyGateway
from jobmitra.modules.ats_v2.database import transaction
from jobmitra.modules.ats_v2.postgres import validate_postgres
from jobmitra.modules.ats_v2.schemas import JobCreate, WorkflowInput

pg_store = fixtures.pg_store


@pytest.fixture
def joined(pg_store):
    (engine, company, _, candidate, _), config = pg_store
    install(engine)
    job = jobs.create_job(
        engine,
        JobCreate(
            company_id=company, title="Synthetic date review", target_date=unified.office_today()
        ),
        CompanyGateway(engine),
    )
    jobs.save_workflow(
        engine, job["id"], WorkflowInput(workflow_mode="DIRECT", workflow_version=0, rounds=[])
    )
    link = jobs.attach_contact(engine, job["id"], candidate)
    with patch.object(
        unified, "office_today", return_value=unified.office_today() - timedelta(days=10)
    ):
        facts = direct_movement.choices(engine, job["id"], link["id"])
        direct_movement.move(
            engine,
            job["id"],
            link["id"],
            direct_movement.DirectMove(
                idempotency_key=uuid4(),
                destination_stage="SELECTED",
                expected_stage=facts["current_stage"],
                expected_round_id=facts["current_round_id"],
                workflow_version=facts["workflow_version"],
            ),
            "LOCAL_DEVELOPMENT",
        )
    original = unified.office_today() - timedelta(days=4)
    unified.outcome(
        engine,
        job["id"],
        link["id"],
        unified.Action(
            action="JOIN",
            effective_on=original,
            actor_name="Synthetic declared recruiter",
            confirmation_evidence="Actual synthetic joining",
            idempotency_key=uuid4(),
        ),
        "LOCAL_DEVELOPMENT",
    )
    return engine, config, job["id"], candidate, link["id"], original


def migrate(engine):
    with transaction(engine) as conn:
        extension.apply_postgres(conn.connection.driver_connection, engine._v12_schema)
    validate_postgres(engine)


def data(joined, **extra):
    engine, _, job, candidate, _, original = joined
    ctx = joining_dates.preview(engine, job, candidate)
    return joining_dates.Correction(
        idempotency_key=uuid4(),
        expected_joined_on=ctx["joined_on"],
        expected_financial_context=ctx["expected_financial_context"],
        joined_on=original + timedelta(days=1),
        actor_name="Synthetic declared recruiter",
        reason="Corrected against joining confirmation",
        confirmed=True,
        **extra,
    )


def change(joined, value):
    return call(joining_dates.correct, joined[0], joined[2], joined[3], value)


def state(engine):
    with engine.connect() as conn:
        return {
            name: [
                dict(r)
                for r in conn.execute(text("SELECT * FROM " + name + " ORDER BY id")).mappings()
            ]
            for name in [
                "jd_candidates",
                "payment_obligations",
                "payment_terms",
                "payment_transactions",
                "recruitment_events",
            ]
        }


def test_required_explicit_migration_and_guard_preservation(joined):
    engine = joined[0]
    assert not joining_dates.preview(engine, joined[2], joined[3])["ready"]
    with pytest.raises(AtsError, match="migration is required"):
        change(joined, data(joined))
    before = state(engine)

    # Caller rollback leaves original guard and every business row untouched.
    class Rollback(Exception):
        pass

    with pytest.raises(Rollback):
        with transaction(engine) as conn:
            extension.apply_postgres(conn.connection.driver_connection, engine._v12_schema)
            raise Rollback()
    assert state(engine) == before
    validate_postgres(engine)
    migrate(engine)
    migrate(engine)
    assert state(engine) == before
    with pytest.raises(IntegrityError, match="transactional audit"):
        with transaction(engine) as conn:
            conn.execute(
                text("UPDATE jd_candidates SET joined_on=:date WHERE id=:id"),
                {"date": (joined[-1] + timedelta(days=1)).isoformat(), "id": joined[4]},
            )
    assert state(engine) == before


def test_correction_canonical_history_retries_and_unchanged_finances(joined):
    engine, _, job, candidate, link, original = joined
    migrate(engine)
    for side in ["CANDIDATE", "COMPANY"]:
        call(
            payments.configure,
            engine,
            link,
            side,
            terms(due_on=unified.office_today() + timedelta(days=30)),
        )
    before = state(engine)
    value = data(joined)
    result = change(joined, value)
    assert result["joined_on"] == value.joined_on.isoformat()
    assert change(joined, value)["joined_on"] == result["joined_on"]
    after = state(engine)
    for table in ["payment_obligations", "payment_terms", "payment_transactions"]:
        assert before[table] == after[table]
    for k, v in before["jd_candidates"][0].items():
        if k not in {
            "joined_on",
            "action_actor_name",
            "action_actor_role",
            "action_request_key",
            "action_request_fingerprint",
        }:
            assert after["jd_candidates"][0][k] == v
    events = [r for r in after["recruitment_events"] if r["event_type"] == "JOINING_DATE_CORRECTED"]
    assert len(events) == 1
    assert json.loads(events[0]["before_json"]) == {"joined_on": original.isoformat()}
    payload = json.loads(events[0]["payload_json"])
    assert (
        payload["actor_name"] == value.actor_name
        and payload["actor_verification_status"] == "SELF_DECLARED_UNVERIFIED"
    )
    assert len(after["recruitment_events"]) == len(before["recruitment_events"]) + 1
    for side in ["CANDIDATE", "COMPANY"]:
        row = payments.listing(engine, side, payments.Filters())["items"][0]
        assert (
            row["joined_on"] == result["joined_on"]
            and row["invoice_eligibility_on"] == (value.joined_on + timedelta(days=30)).isoformat()
        )
    with engine.connect() as conn:
        for view in ["v_candidate_jd_history", "v_company_placement_register"]:
            assert (
                conn.execute(
                    text("SELECT joined_on FROM " + view + " WHERE candidate_id=:c"),
                    {"c": candidate},
                ).scalar()
                == result["joined_on"]
            )


def test_manual_due_and_receipt_conflicts_preserved_and_flagged(joined):
    engine, _, job, candidate, link, original = joined
    migrate(engine)
    account = call(payments.configure, engine, link, "CANDIDATE", terms("100", due_on=original))
    call(
        payments.record_payment,
        engine,
        account["id"],
        receipt("25").model_copy(update={"payment_on": original}),
    )
    before = state(engine)
    value = data(joined)
    ctx = joining_dates.preview(engine, job, candidate, value.joined_on)
    assert len(ctx["conflicts"]) == 2
    with pytest.raises(AtsError, match="acknowledge"):
        change(joined, value)
    assert state(engine) == before
    change(joined, value.model_copy(update={"conflicts_reviewed": True}))
    after = state(engine)
    for table in ["payment_obligations", "payment_terms", "payment_transactions"]:
        assert before[table] == after[table]


def test_stale_dates_finance_validation_and_concurrency(joined):
    engine, _, _, _, link, original = joined
    migrate(engine)
    value = data(joined)
    call(payments.configure, engine, link, "COMPANY", terms())
    with pytest.raises(AtsError, match="Payment records have changed"):
        change(joined, value)
    value = data(joined)

    def attempt(v):
        try:
            change(joined, v)
            return "ok"
        except AtsError as e:
            return e.status

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(
            pool.map(
                attempt,
                [
                    value,
                    value.model_copy(
                        update={
                            "idempotency_key": uuid4(),
                            "joined_on": original + timedelta(days=2),
                        }
                    ),
                ],
            )
        )
    assert sorted(map(str, results)) == ["409", "ok"]
    with pytest.raises(AtsError):
        joining_dates.preview(engine, joined[2] + 12345, joined[3])


def test_transaction_failure_rolls_back_event_and_date(joined):
    engine = joined[0]
    migrate(engine)
    value = data(joined)
    before = state(engine)
    from sqlalchemy import event

    def fail(conn, cursor, statement, parameters, context, executemany):
        if statement.startswith("UPDATE") and "jd_candidates" in statement:
            raise RuntimeError("Synthetic failed update")

    event.listen(engine, "before_cursor_execute", fail)
    try:
        with pytest.raises(RuntimeError, match="Synthetic"):
            change(joined, value)
    finally:
        event.remove(engine, "before_cursor_execute", fail)
    assert state(engine) == before


def test_manifest_portability_and_tamper_detection(joined, monkeypatch):
    engine = joined[0]
    migrate(engine)
    original = extension.source()
    from pathlib import Path

    read = Path.read_bytes
    with monkeypatch.context() as m:
        m.setattr(
            Path,
            "read_bytes",
            lambda p: (
                original.replace(b"\n", b"\r\n") if p.name == "joining_date_v1.sql" else read(p)
            ),
        )
        validate_postgres(engine)
    with monkeypatch.context() as m:
        m.setattr(extension, "source", lambda: original + b"-- actual change\n")
        with pytest.raises(RuntimeError, match="manifest"):
            validate_postgres(engine)


def test_api_authorization_origin_header_and_canonical_email_context(joined):
    from unittest.mock import Mock

    from fastapi.testclient import TestClient
    from test_unified_v12 import HEADERS, OPERATOR

    from jobmitra.main import create_app

    engine, config, job, candidate, _, _ = joined
    migrate(engine)
    value = data(joined)
    path = f"/api/v12/approved/jobs/{job}/candidates/{candidate}/joining-date"
    with (
        patch("jobmitra.main.build_engine", return_value=Mock()),
        TestClient(create_app(config)) as client,
    ):
        headers = {**HEADERS, "Idempotency-Key": str(value.idempotency_key)}
        assert client.get(path).status_code == 403
        assert (
            client.patch(path, json=value.model_dump(mode="json"), headers=headers).status_code
            == 403
        )
        assert (
            client.post("/api/v12/access", json={"token": OPERATOR}, headers=HEADERS).status_code
            == 200
        )
        assert client.get(path).json()["ready"]
        assert (
            client.patch(
                path,
                json=value.model_dump(mode="json"),
                headers={**headers, "Origin": "https://evil.example"},
            ).status_code
            == 403
        )
        assert (
            client.patch(
                path,
                json=value.model_dump(mode="json"),
                headers={**headers, "Idempotency-Key": str(uuid4())},
            ).status_code
            == 422
        )
        assert (
            client.patch(path, json=value.model_dump(mode="json"), headers=headers).status_code
            == 200
        )
        assert (
            client.patch(path, json=value.model_dump(mode="json"), headers=headers).status_code
            == 200
        )
        context = client.get(
            "/api/v12/email-context",
            params={
                "candidate_id": candidate,
                "job_id": job,
                "audience": "CANDIDATE",
                "selected_stage": "JOINED",
            },
        )
        assert (
            context.status_code == 200
            and context.json()["joined_on"] == value.joined_on.isoformat()
        )
        for side in ["CANDIDATE", "COMPANY"]:
            row = client.get("/api/v12/approved/payments/" + side).json()["items"][0]
            assert row["joined_on"] == value.joined_on.isoformat()


def test_financial_warning_flags_and_unchanged_same_date_noop(joined):
    engine = joined[0]
    migrate(engine)
    before = state(engine)
    value = data(joined).model_copy(update={"joined_on": joined[-1]})
    change(joined, value)
    assert state(engine) == before
    account = call(
        payments.configure, engine, joined[4], "CANDIDATE", terms("100", due_on=joined[-1])
    )
    call(
        payments.record_payment,
        engine,
        account["id"],
        receipt("25").model_copy(update={"payment_on": joined[-1]}),
    )
    change(joined, data(joined).model_copy(update={"conflicts_reviewed": True}))
    row = payments.listing(engine, "CANDIDATE", payments.Filters())["items"][0]
    assert len(row["joining_date_conflicts"]) == 2 and row["received_paise"] == "2500"
    assert row["outstanding_paise"] == "7500"


def test_matching_audit_cannot_change_confirmation_or_other_business_fields(joined):
    engine = joined[0]
    migrate(engine)
    value = data(joined)
    change(joined, value)
    before = state(engine)
    # An older correction event cannot authorize an unrelated later transaction.
    with pytest.raises(IntegrityError):
        with transaction(engine) as conn:
            conn.execute(
                text(
                    "UPDATE jd_candidates SET joined_on=:date,action_request_key=:key WHERE id=:id"
                ),
                {"date": joined[-1].isoformat(), "key": str(uuid4()), "id": joined[4]},
            )
    assert state(engine) == before
    with pytest.raises(IntegrityError):
        with transaction(engine) as conn:
            conn.execute(
                text(
                    "UPDATE jd_candidates SET joining_confirmed_at_utc='2020-01-01T00:00:00Z' "
                    "WHERE id=:id"
                ),
                {"id": joined[4]},
            )
    assert state(engine) == before


def test_office_policy_remains_password_free_and_rejects_outside_clients(joined):
    from unittest.mock import Mock

    from fastapi.testclient import TestClient

    from jobmitra.main import create_app

    engine, config, job, candidate, _, _ = joined
    migrate(engine)
    config = config.model_copy(
        update={
            "office_lan_enabled": True,
            "office_lan_cidrs": "192.168.1.0/24",
            "office_lan_hosts": "",
            "unified_v12_local_direct_editing": False,
        }
    )
    value = data(joined)
    path = f"/api/v12/approved/jobs/{job}/candidates/{candidate}/joining-date"
    with (
        patch("jobmitra.main.build_engine", return_value=Mock()),
        TestClient(
            create_app(config), base_url="http://192.168.1.51:8000", client=("192.168.1.20", 12345)
        ) as client,
    ):
        result = client.patch(
            path,
            json=value.model_dump(mode="json"),
            headers={
                "Origin": "http://192.168.1.51:8000",
                "X-Jobmitra-UI": "1",
                "Idempotency-Key": str(value.idempotency_key),
            },
        )
        assert result.status_code == 200
        assert client.get(path, headers={"X-Forwarded-For": "192.168.1.20"}).status_code == 403
    with (
        patch("jobmitra.main.build_engine", return_value=Mock()),
        TestClient(
            create_app(config), base_url="http://192.168.1.51:8000", client=("203.0.113.8", 12345)
        ) as client,
    ):
        assert client.get(path).status_code == 403


def test_old_email_review_fingerprint_rejected_before_mocked_send(joined):
    from jobmitra.modules.email_studio import gmail_history as history
    from jobmitra.modules.email_studio import gmail_recipients as recipients
    from jobmitra.modules.email_studio import gmail_service as gmail

    engine, config, job, candidate, _, _ = joined
    migrate(engine)
    with engine.connect() as conn:
        before = recipients.snapshot(conn, config, candidate, job)
    value = data(joined)
    change(joined, value)
    with engine.connect() as conn:
        after = recipients.snapshot(conn, config, candidate, job)
        assert before["draft_context"] != after["draft_context"]
        assert after["joined_on"] == value.joined_on.isoformat()
        stale = history.SendInput(
            reference=uuid4(),
            subject="Synthetic joining correction review",
            html="<p>Synthetic joining correction</p>",
            plain="Synthetic joining correction",
            intended_recipient="candidate@example.test",
            actual_recipient="candidate@example.test",
            candidate_id=candidate,
            job_id=job,
            template_id="joined",
            communication=None,
            attachment=None,
            draft_context=before["draft_context"],
        )
        with patch.object(gmail, "send") as send, pytest.raises(AtsError, match="changed"):
            recipients.finalize(conn, config, stale)
        send.assert_not_called()


def test_unreviewed_database_guard_body_is_rejected(joined):
    engine = joined[0]
    migrate(engine)
    schema = engine._v12_schema
    before = state(engine)
    with transaction(engine) as conn:
        conn.connection.driver_connection.execute(
            f'CREATE OR REPLACE FUNCTION "{schema}".guard_record() RETURNS trigger '
            "LANGUAGE plpgsql SET search_path=pg_catalog AS $$"
            + extension.expected_guard(schema)
            + "\n-- unreviewed database-side change\n$$;",
            prepare=False,
        )
    assert state(engine) == before
    with pytest.raises(RuntimeError, match="guard mismatch"):
        validate_postgres(engine)
    with pytest.raises(RuntimeError, match="reviewed definition"):
        with transaction(engine) as conn:
            extension.apply_postgres(conn.connection.driver_connection, schema)


def test_any_calendar_date_multiple_edits_survive_reconnect_and_all_canonical_views(joined):
    from datetime import date

    from jobmitra.modules.ats_v2 import approved, onboarding

    engine, _, job, candidate, link, _ = joined
    migrate(engine)
    for side in ("CANDIDATE", "COMPANY"):
        call(payments.configure, engine, link, side, terms(due_on=unified.office_today()))
    before = state(engine)
    today = unified.office_today()
    previous = None
    dates = [
        today - timedelta(days=90),
        today,
        today + timedelta(days=60),
        today - timedelta(days=120),
        today + timedelta(days=90),
        date(2000, 2, 29),
        date(1, 1, 1),
        date(9999, 12, 31),
    ]
    for proposed in dates:
        value = data(joined).model_copy(update={"joined_on": proposed, "conflicts_reviewed": True})
        result = change(joined, value)
        assert change(joined, value)["joined_on"] == proposed.isoformat()
        # A new pool/connection, just as on refresh/restart, reads canonical persistence.
        engine.dispose()
        result = joining_dates.preview(engine, job, candidate)
        assert result["ready"] and result["joined_on"] == proposed.isoformat()
        if proposed.year == 9999:
            assert result["invoice_eligibility_on"] is None and result["follow_up_on"] is None
        else:
            assert result["invoice_eligibility_on"] == (proposed + timedelta(days=30)).isoformat()
        projection = approved.state(engine, candidate_id=candidate)
        assert projection["placements"][0]["joined_on"] == proposed.isoformat()
        assert onboarding.state(engine, job, candidate)["joined_on"] == proposed.isoformat()
        for side in ("CANDIDATE", "COMPANY"):
            row = payments.listing(engine, side, payments.Filters())["items"][0]
            assert row["joined_on"] == proposed.isoformat()
            assert row["due_on"] == today.isoformat()  # Explicit confirmed terms never move.
            assert row["invoice_eligibility_on"] == result["invoice_eligibility_on"]
        with engine.connect() as conn:
            for view in ("v_candidate_jd_history", "v_company_placement_register"):
                assert (
                    conn.scalar(
                        text("SELECT joined_on FROM " + view + " WHERE candidate_id=:c"),
                        {"c": candidate},
                    )
                    == proposed.isoformat()
                )
            record = (
                conn.execute(text("SELECT * FROM jd_candidates WHERE id=:id"), {"id": link})
                .mappings()
                .one()
            )
            assert (
                record["stage_code"] == "JOINED"
                and record["selection_outcome"] == "JOINED_CONFIRMED"
            )
            assert (
                record["joining_confirmed_at_utc"]
                == before["jd_candidates"][0]["joining_confirmed_at_utc"]
            )
        assert proposed != previous
        previous = proposed
    after = state(engine)
    for table in ("payment_obligations", "payment_terms", "payment_transactions"):
        assert after[table] == before[table]
    assert len(
        [e for e in after["recruitment_events"] if e["event_type"] == "JOINING_DATE_CORRECTED"]
    ) == len(dates)
    assert (
        len([e for e in after["recruitment_events"] if e["event_type"] == "JOINING_CONFIRMED"]) == 1
    )
    assert not any(e["event_type"].startswith("EMAIL_SEND") for e in after["recruitment_events"])


@pytest.mark.parametrize("offset", [-90, 0, 90])
def test_initial_explicit_join_confirmation_accepts_past_today_future(pg_store, offset):
    engine, company, _, candidate, _ = pg_store[0]
    install(engine)
    migrate(engine)
    job = jobs.create_job(
        engine,
        JobCreate(
            company_id=company,
            title="Synthetic calendar policy",
            target_date=unified.office_today(),
        ),
        CompanyGateway(engine),
    )
    jobs.save_workflow(engine, job["id"], WorkflowInput(workflow_mode="DIRECT", workflow_version=0))
    link = jobs.attach_contact(engine, job["id"], candidate)
    facts = direct_movement.choices(engine, job["id"], link["id"])
    direct_movement.move(
        engine,
        job["id"],
        link["id"],
        direct_movement.DirectMove(
            idempotency_key=uuid4(),
            destination_stage="SELECTED",
            expected_stage=facts["current_stage"],
            workflow_version=facts["workflow_version"],
        ),
        "LOCAL_DEVELOPMENT",
    )
    target = unified.office_today() + timedelta(days=offset)
    action = unified.Action(
        action="JOIN",
        idempotency_key=uuid4(),
        actor_name="Synthetic recruiter",
        effective_on=target,
        confirmation_evidence="Explicit employee confirmation",
    )
    with engine.connect() as conn:
        assert (
            conn.scalar(
                text("SELECT stage_code FROM jd_candidates WHERE id=:id"), {"id": link["id"]}
            )
            == "SELECTED"
        )
    result = unified.outcome(engine, job["id"], link["id"], action, "LOCAL_DEVELOPMENT")
    assert result["joined_on"] == target.isoformat()
    unified.outcome(engine, job["id"], link["id"], action, "LOCAL_DEVELOPMENT")
    with engine.connect() as conn:
        assert (
            conn.scalar(
                text("SELECT count(*) FROM payment_obligations WHERE jd_candidate_id=:id"),
                {"id": link["id"]},
            )
            == 2
        )
        assert (
            conn.scalar(
                text(
                    "SELECT count(*) FROM recruitment_events WHERE jd_candidate_id=:id "
                    "AND event_type='JOINING_CONFIRMED'"
                ),
                {"id": link["id"]},
            )
            == 1
        )


def test_v1_upgrade_preserves_manifest_and_all_business_rows(joined):
    engine = joined[0]
    with transaction(engine) as conn:
        raw = conn.connection.driver_connection
        raw.execute(
            extension.source().decode().replace("__V12_SCHEMA__", engine._v12_schema), prepare=False
        )
        raw.execute(
            f'INSERT INTO "{engine._v12_schema}".joining_date_versions VALUES (1,%s)',
            (extension.digest(),),
        )
    validate_postgres(engine)  # Old migration remains strictly valid, not ready for wide dates.
    assert not joining_dates.preview(engine, joined[2], joined[3])["ready"]
    before = state(engine)
    migrate(engine)
    migrate(engine)
    assert state(engine) == before
    with engine.connect() as conn:
        assert (
            conn.execute(text("SELECT * FROM joining_date_versions ORDER BY version")).all()
            == extension.markers()
        )
        assert extension.ready(conn)
    assert (
        extension.source()
        == fixtures.ROOT.joinpath("src/jobmitra/modules/ats_v2/joining_date_v1.sql").read_bytes()
    )


@pytest.mark.parametrize("invalid", ["2026-02-30", "2026-13-01", "not-a-date", "", "0000-01-01"])
def test_invalid_calendar_dates_rejected_without_changes(joined, invalid):
    from pydantic import ValidationError

    original = data(joined).model_dump(mode="json")
    original["joined_on"] = invalid
    before = state(joined[0])
    with pytest.raises(ValidationError):
        joining_dates.Correction.model_validate(original)
    assert state(joined[0]) == before


def test_reactivated_date_can_cross_release_date_without_changing_authorization(joined):
    engine, _, job, _, link, _ = joined
    migrate(engine)
    unified.outcome(
        engine,
        job,
        link,
        unified.Action(
            action="REACTIVATE",
            idempotency_key=uuid4(),
            actor_name="Synthetic supervisor",
            effective_on=unified.office_today(),
            reason="Synthetic verified release",
        ),
        "OFFICE_LAN",
    )
    value = data(joined).model_copy(
        update={"joined_on": unified.office_today() + timedelta(days=60)}
    )
    before = state(engine)
    with pytest.raises(AtsError, match="Supervisor"):
        joining_dates.correct(engine, job, joined[3], value, "OPERATOR_TOKEN")
    assert state(engine) == before
    assert (
        call(joining_dates.correct, engine, job, joined[3], value)["joined_on"]
        == value.joined_on.isoformat()
    )
    after = state(engine)
    for key in [
        "stage_code",
        "selection_outcome",
        "eligibility_released_at_utc",
        "eligibility_release_reason",
    ]:
        assert after["jd_candidates"][0][key] == before["jd_candidates"][0][key]


def test_v2_guard_changes_only_joining_date_range_and_keeps_strict_manifest(joined, monkeypatch):
    engine = joined[0]
    migrate(engine)
    before = extension.guard_body(extension.source().decode())
    after = extension.guard_body(extension.policy_source().decode())
    assert after == before.replace(
        "NOT __V12_SCHEMA__.valid_date(NEW.joined_on) "
        "OR NEW.joined_on<NEW.selected_on OR NEW.joined_on>today",
        "NOT __V12_SCHEMA__.valid_date(NEW.joined_on)",
    )
    original = extension.policy_source()
    from pathlib import Path

    read = Path.read_bytes
    with monkeypatch.context() as m:
        m.setattr(
            Path,
            "read_bytes",
            lambda p: (
                original.replace(b"\n", b"\r\n") if p.name == "joining_date_v2.sql" else read(p)
            ),
        )
        validate_postgres(engine)
    with monkeypatch.context() as m:
        m.setattr(extension, "policy_source", lambda: original + b"-- altered SQL\n")
        with pytest.raises(RuntimeError, match="manifest"):
            validate_postgres(engine)


def test_migration_preflight_rejects_wrong_port_before_connecting(pg_store, monkeypatch):
    import sys
    from unittest.mock import Mock

    import migrate_joining_dates as runner

    config = pg_store[1]
    monkeypatch.setattr(runner, "Settings", lambda **kwargs: config)
    connect = Mock()
    monkeypatch.setattr(runner, "build_postgres_engine", connect)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "migrate_joining_dates.py",
            "--expected-host",
            config.db_host,
            "--expected-port",
            "5433",
            "--expected-database",
            config.db_name,
            "--expected-schema",
            config.v12_postgres_schema,
        ],
    )
    with pytest.raises(RuntimeError, match="does not match"):
        runner.main()
    connect.assert_not_called()
