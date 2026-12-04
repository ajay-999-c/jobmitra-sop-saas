"""Additive extension rehearsal on disposable PostgreSQL/SQLite only."""

from uuid import uuid4

import pytest
import test_offer_letter as fixtures
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from jobmitra.modules.ats_v2 import onboarding_store as store_extension
from jobmitra.modules.ats_v2 import unified
from jobmitra.modules.ats_v2.common import utc_now
from jobmitra.modules.ats_v2.database import transaction, validate

offer, multi, fixture_store, live, settings = (
    fixtures.offer,
    fixtures.multi,
    fixtures.fixture_store,
    fixtures.live,
    fixtures.settings,
)
store, v2, pg_store = fixtures.store, fixtures.v2, fixtures.pg_store


def local_state(conn):
    if conn.dialect.name == "postgresql":
        tables = conn.execute(
            text(
                "SELECT table_name FROM information_schema.tables "
                "WHERE table_schema=:schema AND table_type='BASE TABLE'"
            ),
            {"schema": conn.engine._v12_schema},
        ).scalars()
    else:
        tables = conn.execute(text("SELECT name FROM sqlite_master WHERE type='table'")).scalars()
    return {
        name: sorted([repr(tuple(row)) for row in conn.execute(text("SELECT * FROM " + name))])
        for name in tables
        if name not in store_extension.TABLES and not name.startswith("sqlite_")
    }


def install(engine):
    if engine.dialect.name == "postgresql":
        with transaction(engine) as conn:
            store_extension.apply_postgres(conn.connection.driver_connection, engine._v12_schema)
    else:
        store_extension.apply_sqlite(engine)


@pytest.fixture
def ledger(offer):
    engine, config, ctx, draft = offer
    unified.outcome(
        engine,
        ctx["job_id"],
        ctx["jd_candidate_id"],
        unified.Action(
            action="JOIN",
            effective_on=unified.office_today(),
            actor_name="Synthetic employee",
            confirmation_evidence="Synthetic joining confirmed",
            idempotency_key=uuid4(),
        ),
        "LOCAL_DEVELOPMENT",
    )
    install(engine)
    return engine, config, ctx, draft


def insert(conn, table, **data):
    data = {
        "id": str(uuid4()),
        "created_at": utc_now(),
        "actor_context": "SYNTHETIC_TEST",
        "request_key": str(uuid4()),
        "request_hash": "a" * 64,
        **data,
    }
    conn.execute(
        text(
            f"INSERT INTO {table} ("
            + ",".join(data)
            + ") VALUES ("
            + ",".join(":" + key for key in data)
            + ")"
        ),
        data,
    )
    return data["id"]


def obligation(engine, ctx, side="CANDIDATE"):
    with transaction(engine) as conn:
        oid = insert(
            conn, "payment_obligations", jd_candidate_id=ctx["jd_candidate_id"], payer=side
        )
        insert(
            conn,
            "payment_terms",
            obligation_id=oid,
            revision=1,
            amount_paise=1500000,
            due_on=None,
            terms="Employee-confirmed amount; due date unconfirmed",
            note="",
        )
    return oid


def receipt(engine, oid, amount, **extra):
    with transaction(engine) as conn:
        return insert(
            conn,
            "payment_transactions",
            obligation_id=oid,
            amount_paise=amount,
            payment_on=unified.office_today().isoformat(),
            payment_mode="UPI",
            kind="PAYMENT",
            transaction_reference="",
            reference_key="",
            note="",
            reverses_id=None,
            **extra,
        )


def balances(engine, oid):
    with engine.connect() as conn:
        row = (
            conn.execute(text("SELECT * FROM v_payment_balances WHERE id=:id"), {"id": oid})
            .mappings()
            .one()
        )
        return dict(row)


def test_additive_repeat_safe_manifest_and_original_business_fields(offer):
    engine = offer[0]
    with engine.connect() as conn:
        before = local_state(conn)
    install(engine)
    install(engine)
    validate(engine)
    with engine.connect() as conn:
        assert local_state(conn) == before
        for table in store_extension.TABLES - {"onboarding_versions"}:
            assert conn.scalar(text("SELECT count(*) FROM " + table)) == 0
        store_extension.validate(conn)
    with transaction(engine) as conn, pytest.raises(IntegrityError):
        conn.execute(
            text("UPDATE onboarding_versions SET definition_sha256=:hash"), {"hash": "0" * 64}
        )


def test_explicit_transaction_rollback_restores_schema(offer):
    engine = offer[0]
    if engine.dialect.name != "postgresql":
        pytest.skip("PostgreSQL caller-owned DDL transaction rehearsal")
    with engine.connect() as conn:
        before = local_state(conn)
    with pytest.raises(RuntimeError, match="synthetic rollback"):
        with transaction(engine) as conn:
            store_extension.apply_postgres(conn.connection.driver_connection, engine._v12_schema)
            raise RuntimeError("synthetic rollback")
    validate(engine)
    with engine.connect() as conn:
        assert not store_extension.installed(conn)
        assert local_state(conn) == before


def test_confirmed_placement_and_independent_payers_required(offer):
    engine, _, ctx, _ = offer
    install(engine)
    with transaction(engine) as conn, pytest.raises(IntegrityError, match="Confirmed placement"):
        insert(
            conn, "payment_obligations", jd_candidate_id=ctx["jd_candidate_id"], payer="CANDIDATE"
        )


def test_partial_full_and_auditable_reversal_keep_balances_exact(ledger):
    engine, _, ctx, _ = ledger
    candidate, company = obligation(engine, ctx), obligation(engine, ctx, "COMPANY")
    first = receipt(engine, candidate, 500000)
    receipt(engine, candidate, 400000)
    b = balances(engine, candidate)
    assert (b["received_paise"], b["outstanding_paise"]) == (900000, 600000)
    assert balances(engine, company)["received_paise"] == 0
    with pytest.raises(IntegrityError, match="exceeds outstanding"):
        receipt(engine, candidate, 600001)
    receipt(engine, candidate, 600000)
    assert balances(engine, candidate)["outstanding_paise"] == 0
    with transaction(engine) as conn:
        insert(
            conn,
            "payment_transactions",
            obligation_id=candidate,
            kind="REVERSAL",
            amount_paise=500000,
            payment_on=unified.office_today().isoformat(),
            payment_mode="NOT_SPECIFIED",
            transaction_reference="",
            reference_key="",
            note="Synthetic correction with reason",
            reverses_id=first,
        )
    assert balances(engine, candidate)["outstanding_paise"] == 500000
    with transaction(engine) as conn, pytest.raises(IntegrityError):
        conn.execute(
            text("UPDATE payment_transactions SET amount_paise=1 WHERE id=:id"), {"id": first}
        )
    with transaction(engine) as conn, pytest.raises(IntegrityError):
        insert(
            conn,
            "payment_terms",
            obligation_id=candidate,
            revision=2,
            amount_paise=1,
            due_on=None,
            terms="Cannot erase receipts",
            note="",
        )


def test_concurrent_overpayment_is_rejected_even_without_application_lock(ledger):
    from concurrent.futures import ThreadPoolExecutor

    engine, _, ctx, _ = ledger
    oid = obligation(engine, ctx)

    def pay(_):
        try:
            # Deliberately bypass the app's advisory lock to exercise DB protection.
            with engine.begin() as conn:
                insert(
                    conn,
                    "payment_transactions",
                    obligation_id=oid,
                    kind="PAYMENT",
                    amount_paise=1000000,
                    payment_on=unified.office_today().isoformat(),
                    payment_mode="UPI",
                    transaction_reference="",
                    reference_key="",
                    note="",
                    reverses_id=None,
                )
            return True
        except IntegrityError:
            return False

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(pay, range(2))) == [False, True]
    assert balances(engine, oid)["received_paise"] == 1000000


def test_all_extension_sql_hashes_are_line_ending_portable():
    from pathlib import Path
    from unittest.mock import patch

    before = store_extension.digest()
    raw = {
        name: Path(store_extension.__file__).with_name(name).read_bytes()
        for name in store_extension.FILES
    }
    with patch.object(Path, "read_bytes", lambda p: raw[p.name].replace(b"\n", b"\r\n")):
        assert store_extension.digest() == before
    with patch.object(Path, "read_bytes", lambda p: raw[p.name] + b"--changed\n"):
        assert store_extension.digest() != before
