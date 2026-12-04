"""Authoritative ledger calculations, repeat/concurrent requests and scoped history."""

from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from uuid import uuid4

import pytest
import test_onboarding_schema as fixtures
from pydantic import ValidationError
from sqlalchemy import text

from jobmitra.modules.ats_v2 import payments, unified
from jobmitra.modules.ats_v2.common import AtsError
from jobmitra.modules.ats_v2.request_receipts import request_key, set_key

ledger, offer, multi, fixture_store, live, settings = (
    fixtures.ledger,
    fixtures.offer,
    fixtures.multi,
    fixtures.fixture_store,
    fixtures.live,
    fixtures.settings,
)
store, v2, pg_store = fixtures.store, fixtures.v2, fixtures.pg_store


def call(fn, *args):
    data = args[-1]
    token = set_key(str(data.idempotency_key))
    try:
        return fn(*args, "LOCAL_DEVELOPMENT")
    finally:
        request_key.reset(token)


def terms(amount="15000.00", **kw):
    return payments.Terms(
        idempotency_key=uuid4(),
        expected_revision=0,
        amount=amount,
        terms="Employee confirmed synthetic terms, no inferred fee.",
        confirmed=True,
        **kw,
    )


def receipt(amount, **kw):
    return payments.Receipt(
        idempotency_key=uuid4(),
        expected_revision=1,
        amount=amount,
        payment_on=unified.office_today(),
        confirmed=True,
        **kw,
    )


def test_partial_full_closed_and_separate_company_account(ledger):
    engine, _, ctx, _ = ledger
    link = ctx["jd_candidate_id"]
    pending = payments.listing(engine, "CANDIDATE", payments.Filters())
    assert pending["total"] == 1 and pending["items"][0]["status"] == "SETUP_PENDING"
    due = unified.office_today() + timedelta(days=10)
    setup = terms(due_on=due)
    first = call(payments.configure, engine, link, "CANDIDATE", setup)
    assert call(payments.configure, engine, link, "CANDIDATE", setup)["id"] == first["id"]
    assert first["amount_paise"] == "1500000" and first["status"] == "NOT_DUE"
    one = receipt("5000.00", transaction_reference="Synthetic-1")
    call(payments.record_payment, engine, first["id"], one)
    call(payments.record_payment, engine, first["id"], one)
    second = call(payments.record_payment, engine, first["id"], receipt("4000"))
    assert second["received_paise"] == "900000" and second["outstanding_paise"] == "600000"
    closed = call(payments.record_payment, engine, first["id"], receipt("6000"))
    assert closed["outstanding_paise"] == "0" and closed["status"] == "PAID"
    company = call(payments.configure, engine, link, "COMPANY", terms("25000"))
    assert company["received_paise"] == "0" and company["status"] == "TERMS_UNCONFIRMED"
    listing = payments.listing(
        engine,
        "COMPANY",
        payments.Filters(search="Synthetic", status="TERMS_UNCONFIRMED", page_size=10),
    )
    assert (
        listing["total"] == 1
        and listing["items"][0]["invoice_eligibility_on"]
        == (unified.office_today() + timedelta(days=30)).isoformat()
    )
    history = payments.history(engine, first["id"])
    assert len(history["transactions"]) == 3
    with engine.connect() as conn:
        assert (
            conn.scalar(
                text("SELECT status FROM job_descriptions WHERE id=:id"), {"id": ctx["job_id"]}
            )
            == "ACTIVE"
        )
        assert (
            conn.scalar(
                text("SELECT selection_outcome FROM jd_candidates WHERE id=:id"), {"id": link}
            )
            == "JOINED_CONFIRMED"
        )


def test_invalid_overpayment_duplicate_reference_stale_terms_and_reversal(ledger):
    engine, _, ctx, _ = ledger
    row = call(payments.configure, engine, ctx["jd_candidate_id"], "CANDIDATE", terms("100.01"))
    for value in ["0", "-1", "1.001", "1e2", "NaN", "100000000001"]:
        with pytest.raises(ValidationError):
            receipt(value)
    with pytest.raises(AtsError, match="exceeds"):
        call(payments.record_payment, engine, row["id"], receipt("101"))
    call(
        payments.record_payment, engine, row["id"], receipt("50.01", transaction_reference="Ref-1")
    )
    with pytest.raises(AtsError, match="already recorded"):
        call(
            payments.record_payment, engine, row["id"], receipt("10", transaction_reference="ref-1")
        )
    with pytest.raises(AtsError, match="changed"):
        call(payments.configure, engine, ctx["jd_candidate_id"], "CANDIDATE", terms("200"))
    history = payments.history(engine, row["id"])
    original = history["transactions"][0]
    correction = payments.Reverse(
        idempotency_key=uuid4(),
        expected_revision=1,
        payment_on=unified.office_today(),
        note="Synthetic mistaken receipt",
        confirmed=True,
    )
    token = set_key(str(correction.idempotency_key))
    try:
        reverse = payments.record_payment(
            engine, row["id"], correction, "LOCAL_DEVELOPMENT", reverse_id=original["id"]
        )
        payments.record_payment(
            engine, row["id"], correction, "LOCAL_DEVELOPMENT", reverse_id=original["id"]
        )
    finally:
        request_key.reset(token)
    assert reverse["received_paise"] == "0" and reverse["outstanding_paise"] == "10001"
    history = payments.history(engine, row["id"])
    assert len(history["transactions"]) == 2
    assert history["transactions"][1]["reverses_id"] == original["id"]


def test_concurrent_overpayment_prevented(ledger):
    engine, _, ctx, _ = ledger
    row = call(payments.configure, engine, ctx["jd_candidate_id"], "COMPANY", terms("15000"))

    def pay():
        try:
            call(payments.record_payment, engine, row["id"], receipt("8000"))
            return "saved"
        except AtsError as error:
            return error.status_code if hasattr(error, "status_code") else "rejected"

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: pay(), range(2)))
    assert results.count("saved") == 1
    history = payments.history(engine, row["id"])
    assert history["balance"]["received_paise"] == "800000"
    assert len(history["transactions"]) == 1


def test_setup_requires_actual_joining_and_no_migration_is_automatic(offer):
    engine, _, ctx, _ = offer
    with pytest.raises(AtsError, match="migration is required"):
        call(payments.configure, engine, ctx["jd_candidate_id"], "CANDIDATE", terms())
    fixtures.install(engine)
    with pytest.raises(AtsError, match="confirmed placement"):
        call(payments.configure, engine, ctx["jd_candidate_id"], "CANDIDATE", terms())
    assert payments.listing(engine, "COMPANY", payments.Filters())["total"] == 0


@pytest.mark.parametrize(
    "delta,expected", [(10, "NOT_DUE"), (7, "DUE_SOON"), (0, "DUE_SOON"), (-1, "OVERDUE")]
)
def test_deadlines_and_partial_receipts_keep_deadline_status(delta, expected):
    today = unified.office_today()
    row = {
        "amount_paise": 1500000,
        "outstanding_paise": 600000,
        "due_on": (today + timedelta(days=delta)).isoformat(),
    }
    assert payments.status(row, today) == expected
    assert payments.status({**row, "outstanding_paise": 0}, today) == "PAID"
    assert payments.status({**row, "due_on": None}, today) == "TERMS_UNCONFIRMED"


def test_terms_revisions_are_auditable_and_cannot_erase_received_amounts(ledger):
    engine, _, ctx, _ = ledger
    row = call(payments.configure, engine, ctx["jd_candidate_id"], "CANDIDATE", terms("100"))
    call(payments.record_payment, engine, row["id"], receipt("50"))
    changes = dict(
        idempotency_key=uuid4(),
        expected_revision=1,
        amount="40",
        terms="Synthetic corrected agreement",
        note="Employee corrected payable terms",
        confirmed=True,
    )
    with pytest.raises(AtsError, match="erase received"):
        call(
            payments.configure,
            engine,
            ctx["jd_candidate_id"],
            "CANDIDATE",
            payments.Terms(**changes),
        )
    corrected = call(
        payments.configure,
        engine,
        ctx["jd_candidate_id"],
        "CANDIDATE",
        payments.Terms(**{**changes, "amount": "75"}),
    )
    assert corrected["revision"] == 2 and corrected["outstanding_paise"] == "2500"
    history = payments.history(engine, row["id"])
    assert [t["revision"] for t in history["terms"]] == [2, 1]
    assert history["terms"][1]["amount_paise"] == "10000"


def test_api_preserves_protected_access_origin_and_supervisor_corrections(ledger):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from pydantic import SecretStr

    from jobmitra.modules.ats_v2.payment_router import router
    from jobmitra.modules.ats_v2.unified_access import COOKIE, issue

    engine, config, ctx, _ = ledger
    config = config.model_copy(
        update={
            "unified_v12_local_direct_editing": False,
            "office_lan_enabled": False,
            "unified_v12_operator_token": SecretStr("synthetic-operator"),
            "unified_v12_supervisor_token": SecretStr("synthetic-supervisor"),
        }
    )
    app = FastAPI()
    app.state.settings, app.state.ats_v2_engine = config, engine
    app.include_router(router, prefix="/api/v12/approved")
    row = call(payments.configure, engine, ctx["jd_candidate_id"], "CANDIDATE", terms("100"))
    call(payments.record_payment, engine, row["id"], receipt("50"))
    original = payments.history(engine, row["id"])["transactions"][0]
    correction = payments.Reverse(
        idempotency_key=uuid4(),
        expected_revision=1,
        payment_on=unified.office_today(),
        note="Synthetic correction reason",
        confirmed=True,
    )
    path = (
        "/api/v12/approved/payments/obligations/"
        + row["id"]
        + "/transactions/"
        + original["id"]
        + "/reverse"
    )
    headers = {
        "Origin": "http://testserver",
        "X-Jobmitra-UI": "1",
        "Idempotency-Key": str(correction.idempotency_key),
    }
    with TestClient(app) as client:
        assert client.get("/api/v12/approved/payments/CANDIDATE").status_code == 403
        client.cookies.set(COOKIE, issue(config, "synthetic-operator"))
        assert (
            client.get("/api/v12/approved/payments/CANDIDATE?page=1&page_size=20").status_code
            == 200
        )
        assert (
            client.post(path, json=correction.model_dump(mode="json"), headers=headers).status_code
            == 403
        )
        client.cookies.set(COOKIE, issue(config, "synthetic-supervisor"))
        assert (
            client.post(
                path,
                json=correction.model_dump(mode="json"),
                headers={**headers, "Origin": "https://evil.invalid"},
            ).status_code
            == 403
        )
        assert (
            client.post(path, json=correction.model_dump(mode="json"), headers=headers).status_code
            == 200
        )
