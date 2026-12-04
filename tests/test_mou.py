"""Contract generation on disposable stores; Gmail is always mocked."""

import base64
import hashlib
import json
from email import policy
from email.parser import BytesParser
from io import BytesIO
from unittest.mock import patch
from uuid import uuid4

import pytest
import test_offer_letter as fixtures
from pydantic import ValidationError
from pypdf import PdfReader
from sqlalchemy import text

from jobmitra.modules.ats_v2 import mou_documents as mou
from jobmitra.modules.ats_v2 import mou_pdf, proposal_storage, unified
from jobmitra.modules.ats_v2.common import AtsError
from jobmitra.modules.email_studio import gmail_history as audit
from jobmitra.modules.email_studio import gmail_service as gmail
from jobmitra.modules.email_studio.gmail_recipients import Recipient

offer, multi, fixture_store, live, settings = (
    fixtures.offer,
    fixtures.multi,
    fixtures.fixture_store,
    fixtures.live,
    fixtures.settings,
)
store, v2, pg_store = fixtures.store, fixtures.v2, fixtures.pg_store


def terms():
    return mou.Terms(
        candidate_name="Synthetic Email Candidate",
        mou_date="2026-12-03",
        position="QA Engineer",
        client_name="Infomatrix Inc. Technologies",
        proposed_joining_date="2026-12-07",
        contract_duration_months=6,
        monthly_ctc_amount=100000,
        work_schedule="US shift · 5 days a week · 9 hours/day, including a 1-hour break",
        probation_period="15–30",
        signatory_designation="Authorized Signatory",
    )


@pytest.fixture
def contract(offer, tmp_path):
    engine, config, ctx, old = offer
    config = config.model_copy(
        update={
            "unified_v12_proposals_enabled": True,
            "unified_v12_proposal_storage_root": tmp_path / "private-mou",
        }
    )
    context = mou.context(engine, ctx["job_id"], ctx["candidate_id"])
    data = mou.Generate(
        terms=terms(),
        expected_context=context["expected_context"],
        reviewed=True,
        authorized_contract=True,
        idempotency_key=uuid4(),
    )
    return engine, config, ctx, data, old


def generate(contract, data=None):
    engine, config, ctx, original, _ = contract
    return mou.generate(
        engine,
        ctx["job_id"],
        ctx["candidate_id"],
        data or original,
        "LOCAL_DEVELOPMENT",
        mou.ready(config),
    )


def draft(contract, row):
    _, _, _, _, old = contract
    return old.model_copy(
        update={
            "reference": uuid4(),
            "template_id": "mou",
            "attachment": None,
            "mou_document_id": uuid4() if row is None else row["id"],
        }
    )


def reviewed(contract, data):
    engine, config, *_ = contract
    result = audit.review(engine, config, data)
    return data.model_copy(
        update={"review_digest": result["review_digest"], "acknowledge_recipient_risk": True}
    )


def test_contract_pdf_exact_terms_versions_idempotency_and_no_stage_changes(contract):
    engine, config, ctx, data, _ = contract
    with engine.connect() as conn:
        before = dict(
            conn.execute(
                text("SELECT * FROM jd_candidates WHERE id=:id"), {"id": ctx["jd_candidate_id"]}
            )
            .mappings()
            .one()
        )
    row = generate(contract)
    assert generate(contract) == row
    assert row["version"] == 1 and row["employment_type"] == "Contract"
    assert row["employer"] == "e-Friend Technologies"
    assert not {"storage_key", "request_hash", "request_key"} & row.keys()
    with engine.connect() as conn:
        _, blob = mou.read(conn, mou.ready(config), ctx["job_id"], ctx["candidate_id"], row["id"])
        after = dict(
            conn.execute(
                text("SELECT * FROM jd_candidates WHERE id=:id"), {"id": ctx["jd_candidate_id"]}
            )
            .mappings()
            .one()
        )
    assert before == after
    assert hashlib.sha256(blob).hexdigest() == row["sha256"]
    pdf = PdfReader(BytesIO(blob))
    assert len(pdf.pages) == 2
    extracted = " ".join(" ".join(p.extract_text().split()) for p in pdf.pages)
    assert "₹1,00,000" in extracted and "Rupees One Lakh Only" in extracted
    assert "Vishal Agraval" in extracted and "15–30 days" in extracted
    assert "On or before 07 December 2026" in extracted
    assert "Page 1 of 2" in extracted and "Page 2 of 2" in extracted
    # Every supplied contractual paragraph/list item survives unchanged, modulo PDF wrapping.
    html = mou_pdf.html(mou.values(data.terms))
    tree = mou_pdf.Document(html).root.all("main")[0]
    from html import unescape

    for node in tree.all("p") + tree.all("li") + tree.all("h3"):
        plain = unescape(__import__("re").sub("<[^>]+>", "", node.inline()))
        assert " ".join(plain.split()) in extracted
    second = generate(contract, data.model_copy(update={"idempotency_key": uuid4()}))
    assert second["id"] != row["id"] and second["version"] == 2
    history = mou.history(engine, ctx["job_id"], ctx["candidate_id"])["items"]
    assert len(history) == 2 and history[0]["status"] == "MoU ready to send"


def test_mou_mime_uses_saved_bytes_exclusively_and_sent_requires_acceptance(contract):
    engine, config, ctx, _, _ = contract
    row = generate(contract)
    data = reviewed(contract, draft(contract, row))
    review = audit.review(engine, config, data)
    assert review["attachment"]["document_id"] == row["id"]
    sent = []
    with patch.object(
        gmail,
        "send",
        side_effect=lambda _, raw: (
            sent.append(raw) or {"message_id": "mock-mou", "thread_id": "mock-thread"}
        ),
    ) as sending:
        result = audit.dispatch(engine, config, data)
        assert result["status"] == "Accepted by Gmail"
        # Changed text and new reference still cannot resend this document accidentally.
        changed = data.model_copy(update={"reference": uuid4(), "subject": "Changed subject"})
        assert (
            audit.dispatch(engine, config, changed)["email_reference"] == result["email_reference"]
        )
        sending.assert_called_once()
    mime = BytesParser(policy=policy.default).parsebytes(base64.urlsafe_b64decode(sent[0]))
    assert (
        "multicandidate@example.test" in mime["To"] and mime["Cc"] is None and mime["Bcc"] is None
    )
    parts = list(mime.iter_attachments())
    assert len(parts) == 1 and parts[0].get_filename() == row["filename"]
    assert hashlib.sha256(parts[0].get_payload(decode=True)).hexdigest() == row["sha256"]
    assert (
        mou.history(engine, ctx["job_id"], ctx["candidate_id"])["items"][0]["status"] == "MoU sent"
    )
    with engine.connect() as conn:
        entry = audit.history(conn, ctx["candidate_id"])[0]
        assert "file_base64" not in json.dumps(entry)
        assert (
            conn.scalar(
                text("SELECT stage_code FROM jd_candidates WHERE id=:id"),
                {"id": ctx["jd_candidate_id"]},
            )
            == "SELECTED"
        )


def test_mou_rejects_additional_or_manual_recipients_and_wrong_ownership(contract):
    engine, config, ctx, _, _ = contract
    row = generate(contract)
    data = draft(contract, row)
    for recipients in [
        data.recipients + [Recipient(type="BCC", source="manual", email="other@example.test")],
        [Recipient(source="manual", email="multicandidate@example.test")],
    ]:
        with pytest.raises(AtsError, match="exclusively"):
            audit.review(engine, config, data.model_copy(update={"recipients": recipients}))
    with pytest.raises(AtsError, match="does not belong"):
        audit.review(engine, config, draft(contract, None))
    with engine.connect() as conn, pytest.raises(AtsError):
        mou.read(conn, mou.ready(config), ctx["job_id"] + 99, ctx["candidate_id"], row["id"])
    with pytest.raises(AtsError):
        audit.review(engine, config, data.model_copy(update={"template_id": "selected"}))


def test_stale_selection_failure_cleanup_and_stored_hash_validation(contract):
    engine, config, ctx, data, _ = contract
    with pytest.raises(AtsError, match="changed"):
        generate(contract, data.model_copy(update={"expected_context": "0" * 64}))
    with patch.object(proposal_storage, "publish", side_effect=AtsError("unsafe", 503)):
        with pytest.raises(AtsError):
            generate(contract)
    assert mou.history(engine, ctx["job_id"], ctx["candidate_id"])["items"] == []
    row = generate(contract)
    with patch.object(proposal_storage, "read", return_value=b"changed"):
        with engine.connect() as conn, pytest.raises(AtsError, match="checksum"):
            mou.read(conn, mou.ready(config), ctx["job_id"], ctx["candidate_id"], row["id"])
    unified.outcome(
        engine,
        ctx["job_id"],
        ctx["jd_candidate_id"],
        unified.Action(
            action="JOIN",
            effective_on=unified.office_today(),
            actor_name="Synthetic employee",
            idempotency_key=uuid4(),
            confirmation_evidence="Synthetic actual joining confirmation",
        ),
        "LOCAL_DEVELOPMENT",
    )
    with pytest.raises(AtsError, match="unresolved selection"):
        generate(contract, data.model_copy(update={"idempotency_key": uuid4()}))
    # Historical download remains available after actual joining.
    with engine.connect() as conn:
        assert mou.read(conn, mou.ready(config), ctx["job_id"], ctx["candidate_id"], row["id"])[1]


def test_unknown_or_post_acceptance_history_failure_cannot_duplicate(contract):
    engine, config, ctx, _, _ = contract
    row = generate(contract)
    data = reviewed(contract, draft(contract, row))
    append = audit._append

    def interrupted(conn, kind, entry):
        if kind == audit.RESULT:
            raise RuntimeError("synthetic post-acceptance history outage")
        append(conn, kind, entry)

    with patch.object(
        gmail, "send", return_value={"message_id": "mock", "thread_id": "mock"}
    ) as send:
        with patch.object(audit, "_append", side_effect=interrupted), pytest.raises(RuntimeError):
            audit.dispatch(engine, config, data)
        changed = data.model_copy(update={"reference": uuid4(), "subject": "Re-edited draft"})
        assert audit.dispatch(engine, config, changed)["status"] == "Sending"
        send.assert_called_once()
    assert (
        mou.history(engine, ctx["job_id"], ctx["candidate_id"])["items"][0]["status"]
        == "MoU ready to send"
    )


def test_concurrent_generation_and_failed_database_insert_cleanup(contract):
    from concurrent.futures import ThreadPoolExecutor

    from sqlalchemy import event

    engine, config, ctx, _, _ = contract

    def reject_insert(conn, cursor, statement, parameters, context, executemany):
        if (
            statement.startswith("INSERT INTO")
            and "recruitment_events" in statement
            and "MOU_GENERATED" in statement
        ):
            raise RuntimeError("synthetic insert failure")

    event.listen(engine, "before_cursor_execute", reject_insert)
    try:
        with pytest.raises(RuntimeError, match="synthetic insert"):
            generate(contract)
    finally:
        event.remove(engine, "before_cursor_execute", reject_insert)
    assert list(mou.ready(config).iterdir()) == []
    assert mou.history(engine, ctx["job_id"], ctx["candidate_id"])["items"] == []
    with ThreadPoolExecutor(max_workers=2) as pool:
        rows = list(pool.map(lambda _: generate(contract), range(2)))
    assert rows[0] == rows[1]
    assert len(list(mou.ready(config).iterdir())) == 1
    assert len(mou.history(engine, ctx["job_id"], ctx["candidate_id"])["items"]) == 1


def test_template_line_endings_and_real_content_changes():
    from pathlib import Path

    original = mou_pdf.source()
    with patch.object(Path, "read_bytes", return_value=original.replace("\n", "\r\n").encode()):
        assert mou_pdf.source() == original
    with patch.object(
        Path, "read_bytes", return_value=original.replace("Contract", "Changed").encode()
    ):
        with pytest.raises(AtsError, match="checksum"):
            mou_pdf.source()


@pytest.mark.parametrize("value", ["365-0", "366", "-1", "1.5", "30 days", "1-2-3"])
def test_probation_validation(value):
    with pytest.raises(ValidationError):
        mou.Terms(**{**terms().model_dump(), "probation_period": value})


def test_reference_integrity_fixed_values_and_required_review():
    from pathlib import Path

    assert mou_pdf.source() == Path("Jobmitra_MoU_PDF_Template.html").read_text(encoding="utf-8")
    payload = dict(
        terms=terms(),
        expected_context="a" * 64,
        idempotency_key=uuid4(),
        reviewed=True,
        authorized_contract=True,
    )
    for key in ["reviewed", "authorized_contract"]:
        with pytest.raises(ValidationError):
            mou.Generate(**{**payload, key: False})
    for extra in ["employer", "employment_type", "signatory_name", "working_hours"]:
        with pytest.raises(ValidationError):
            mou.Terms(**{**terms().model_dump(), extra: "changed"})
    values = mou.values(terms())
    assert values["work_schedule"] == terms().work_schedule
    assert (
        mou.words(999999999)
        == "Ninety Nine Crore Ninety Nine Lakh Ninety Nine Thousand Nine Hundred Ninety Nine"
    )


def test_protected_routes_keep_operator_same_origin_and_ownership_checks(contract):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from pydantic import SecretStr

    from jobmitra.modules.ats_v2.mou_router import router
    from jobmitra.modules.ats_v2.unified_access import COOKIE, issue

    engine, config, ctx, data, _ = contract
    operator, supervisor = "synthetic-operator-token", "synthetic-supervisor-token"
    config = config.model_copy(
        update={
            "unified_v12_local_direct_editing": False,
            "office_lan_enabled": False,
            "unified_v12_operator_token": SecretStr(operator),
            "unified_v12_supervisor_token": SecretStr(supervisor),
        }
    )
    app = FastAPI()
    app.state.settings, app.state.ats_v2_engine = config, engine
    app.include_router(router, prefix="/api/v12/approved")
    base = f"/api/v12/approved/jobs/{ctx['job_id']}/candidates/{ctx['candidate_id']}/mou"
    headers = {
        "Origin": "http://testserver",
        "X-Jobmitra-UI": "1",
        "Idempotency-Key": str(data.idempotency_key),
    }
    with TestClient(app) as client:
        assert client.get(base).status_code == 403
        client.cookies.set(COOKIE, issue(config, operator))
        assert (
            client.post(
                base,
                json={**data.model_dump(mode="json"), "authorized_contract": False},
                headers=headers,
            ).status_code
            == 422
        )
        assert (
            client.post(
                base,
                json=data.model_dump(mode="json"),
                headers={**headers, "Origin": "https://evil.invalid"},
            ).status_code
            == 403
        )
        response = client.post(base, json=data.model_dump(mode="json"), headers=headers)
        assert response.status_code == 201, response.text
        row = response.json()
        client.cookies.set(COOKIE, issue(config, supervisor))
        pdf = client.get(base + "/" + row["id"] + "/pdf?download=true")
        assert pdf.status_code == 200 and hashlib.sha256(pdf.content).hexdigest() == row["sha256"]
        assert "attachment;" in pdf.headers["content-disposition"]
        assert client.get(base + "/" + str(uuid4()) + "/pdf").status_code == 404
        workspace = client.get(base + "/workspace")
        assert workspace.status_code == 200
        assert "'sha256-" in workspace.headers["content-security-policy"]
        before = mou.history(engine, ctx["job_id"], ctx["candidate_id"])
        preview = client.post(
            base + "/preview",
            json={
                "terms": data.terms.model_dump(mode="json"),
                "expected_context": data.expected_context,
            },
            headers=headers,
        )
        assert preview.status_code == 200 and "Terms and Conditions" in preview.text
        assert mou.history(engine, ctx["job_id"], ctx["candidate_id"]) == before
