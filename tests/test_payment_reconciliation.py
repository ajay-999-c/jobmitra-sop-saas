"""Confirmed placement accounts are atomic, repeat-safe and never inferred charges."""

from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
from uuid import uuid4

import pytest
import test_offer_letter as fixtures
from sqlalchemy import text
from test_onboarding_schema import install
from test_payments import call, terms

from jobmitra.modules.ats_v2 import payments, unified
from jobmitra.modules.ats_v2.database import transaction

offer, multi, fixture_store, live, settings = (
    fixtures.offer,
    fixtures.multi,
    fixtures.fixture_store,
    fixtures.live,
    fixtures.settings,
)
store, v2, pg_store = fixtures.store, fixtures.v2, fixtures.pg_store


def join(engine, ctx, data=None):
    data = data or unified.Action(
        action="JOIN",
        effective_on=unified.office_today(),
        actor_name="Synthetic employee",
        confirmation_evidence="Synthetic actual joining",
        idempotency_key=uuid4(),
    )
    return unified.outcome(engine, ctx["job_id"], ctx["jd_candidate_id"], data, "LOCAL_DEVELOPMENT")


def test_join_atomically_opens_both_accounts_without_inventing_money(offer):
    engine, _, ctx, _ = offer
    install(engine)
    data = unified.Action(
        action="JOIN",
        effective_on=unified.office_today(),
        actor_name="Synthetic employee",
        confirmation_evidence="Synthetic actual joining",
        idempotency_key=uuid4(),
    )
    join(engine, ctx, data)
    join(engine, ctx, data)
    for payer in ("CANDIDATE", "COMPANY"):
        rows = payments.listing(engine, payer, payments.Filters())
        assert rows["total"] == 1
        row = rows["items"][0]
        assert row["jd_candidate_id"] == ctx["jd_candidate_id"]
        assert row["candidate_id"] == ctx["candidate_id"] and row["job_id"] == ctx["job_id"]
        assert row["obligation_id"] and row["revision"] is None
        assert row["amount_paise"] is None and row["due_on"] is None
        assert row["status"] == "SETUP_PENDING"
    with engine.connect() as conn:
        assert conn.scalar(text("SELECT count(*) FROM payment_obligations")) == 2
        assert conn.scalar(text("SELECT count(*) FROM payment_terms")) == 0
        assert conn.scalar(text("SELECT count(*) FROM payment_transactions")) == 0
        assert (
            conn.scalar(
                text("SELECT count(*) FROM recruitment_events WHERE event_type='JOINING_CONFIRMED'")
            )
            == 1
        )
        assert (
            conn.scalar(
                text(
                    "SELECT count(*) FROM recruitment_events "
                    "WHERE event_type='PAYMENT_ACCOUNT_OPENED'"
                )
            )
            == 2
        )
    for payer in ("CANDIDATE", "COMPANY"):
        initial = payments.listing(engine, payer, payments.Filters())["items"][0]
        configured = call(payments.configure, engine, ctx["jd_candidate_id"], payer, terms("10.01"))
        assert configured["id"] == initial["obligation_id"]
        assert configured["revision"] == 1 and configured["amount_paise"] == "1001"
        assert configured["received_paise"] == "0"


def test_account_failure_rolls_back_join_and_history(offer):
    engine, _, ctx, _ = offer
    install(engine)
    with patch.object(payments, "ensure_accounts", side_effect=RuntimeError("synthetic failure")):
        with pytest.raises(RuntimeError, match="synthetic failure"):
            join(engine, ctx)
    with engine.connect() as conn:
        row = conn.execute(
            text("SELECT selection_outcome,joined_on FROM jd_candidates WHERE id=:id"),
            {"id": ctx["jd_candidate_id"]},
        ).one()
        assert tuple(row) == ("PENDING_JOINING", None)
        assert conn.scalar(text("SELECT count(*) FROM payment_obligations")) == 0
        assert (
            conn.scalar(
                text("SELECT count(*) FROM recruitment_events WHERE event_type='JOINING_CONFIRMED'")
            )
            == 0
        )


def test_read_only_plan_and_concurrent_backfill_preserve_terms_and_business_rows(offer):
    engine, _, ctx, _ = offer
    join(engine, ctx)  # Existing pre-extension placement, exactly like the office database.
    plan = payments.reconcile_accounts(engine, "SYNTHETIC")
    assert plan["migration_required"] and plan["missing_accounts"] == 2
    install(engine)
    configured = call(
        payments.configure, engine, ctx["jd_candidate_id"], "COMPANY", terms("123.45")
    )
    before = payments.history(engine, configured["id"])
    plan = payments.reconcile_accounts(engine, "SYNTHETIC")
    assert not plan["migration_required"] and plan["missing_accounts"] == 1
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(
            pool.map(
                lambda _: payments.reconcile_accounts(engine, "SYNTHETIC", apply=True), range(2)
            )
        )
    assert sum(row["created_accounts"] for row in results) == 1
    assert all(row["original_business_records_preserved"] for row in results)
    assert payments.history(engine, configured["id"]) == before
    assert payments.reconcile_accounts(engine, "SYNTHETIC", apply=True)["created_accounts"] == 0


def test_not_joined_never_creates_accounts(offer):
    engine, _, ctx, _ = offer
    install(engine)
    unified.outcome(
        engine,
        ctx["job_id"],
        ctx["jd_candidate_id"],
        unified.Action(
            action="NOT_JOINED",
            effective_on=unified.office_today(),
            reason="Synthetic declined joining",
            actor_name="Synthetic employee",
            idempotency_key=uuid4(),
        ),
        "LOCAL_DEVELOPMENT",
    )
    result = payments.reconcile_accounts(engine, "SYNTHETIC", apply=True)
    assert result["created_accounts"] == 0
    with engine.connect() as conn:
        assert conn.scalar(text("SELECT count(*) FROM payment_obligations")) == 0


def test_account_insert_failure_rolls_back_both_payers(offer):
    engine, _, ctx, _ = offer
    join(engine, ctx)
    install(engine)
    with patch.object(payments, "audit", side_effect=RuntimeError("synthetic audit failure")):
        with pytest.raises(RuntimeError, match="synthetic audit failure"):
            payments.reconcile_accounts(engine, "SYNTHETIC", apply=True)
    with engine.connect() as conn:
        assert conn.scalar(text("SELECT count(*) FROM payment_obligations")) == 0


def test_existing_pre_extension_join_replay_can_reconcile_missing_accounts(offer):
    engine, _, ctx, _ = offer
    data = unified.Action(
        action="JOIN",
        effective_on=unified.office_today(),
        actor_name="Synthetic employee",
        confirmation_evidence="Synthetic confirmed",
        idempotency_key=uuid4(),
    )
    join(engine, ctx, data)
    install(engine)
    join(engine, ctx, data)
    assert payments.reconcile_accounts(engine, "SYNTHETIC")["missing_accounts"] == 0


def test_unconfirmed_membership_cannot_initialize_accounts(offer):
    from jobmitra.modules.ats_v2.common import AtsError, one

    engine, _, ctx, _ = offer
    install(engine)
    with transaction(engine) as conn, pytest.raises(AtsError, match="confirmed placement"):
        payments.ensure_accounts(
            conn, one(conn, "jd_candidates", ctx["jd_candidate_id"]), "SYNTHETIC"
        )
