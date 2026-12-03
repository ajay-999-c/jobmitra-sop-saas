"""Offer bytes are validated in memory and sent only through mocked Gmail."""

import base64
import hashlib
import json
from email import policy
from email.parser import BytesParser
from io import BytesIO
from unittest.mock import patch
from uuid import uuid4
from zipfile import ZipFile

import pytest
import test_gmail_recipients as fixtures
from pypdf import PdfWriter
from sqlalchemy import text

from jobmitra.modules.ats_v2 import direct_movement, jobs
from jobmitra.modules.ats_v2.common import AtsError
from jobmitra.modules.ats_v2.schemas import WorkflowInput
from jobmitra.modules.email_studio import gmail_history as audit
from jobmitra.modules.email_studio import gmail_service as gmail
from jobmitra.modules.email_studio.offer_attachments import MAX_BYTES, OfferAttachment

multi, fixture_store, live, settings = (
    fixtures.multi,
    fixtures.fixture_store,
    fixtures.live,
    fixtures.settings,
)
store, v2, pg_store = fixtures.store, fixtures.v2, fixtures.pg_store


def pdf_bytes(title="Synthetic authoritative offer"):
    out = BytesIO()
    writer = PdfWriter()
    writer.add_blank_page(width=100, height=100)
    writer.add_metadata({"/Title": title})
    writer.write(out)
    return out.getvalue()


def attachment(ctx, blob=None, filename="offer.pdf"):
    return OfferAttachment(
        candidate_id=ctx["candidate_id"],
        job_id=ctx["job_id"],
        filename=filename,
        file_base64=base64.b64encode(blob or pdf_bytes()).decode(),
    )


@pytest.fixture
def offer(multi):
    engine, config, ctx, _ = multi
    jobs.save_workflow(
        engine, ctx["job_id"], WorkflowInput(workflow_mode="DIRECT", workflow_version=0, rounds=[])
    )
    facts = direct_movement.choices(engine, ctx["job_id"], ctx["jd_candidate_id"])
    direct_movement.move(
        engine,
        ctx["job_id"],
        ctx["jd_candidate_id"],
        direct_movement.DirectMove(
            idempotency_key=uuid4(),
            destination_stage="SELECTED",
            expected_stage=facts["current_stage"],
            expected_round_id=facts["current_round_id"],
            workflow_version=facts["workflow_version"],
        ),
        "LOCAL_DEVELOPMENT",
    )
    data = fixtures.draft(multi, template="selected").model_copy(
        update={"template_id": "offer_letter", "attachment": attachment(ctx)}
    )
    return engine, config, ctx, data


def reviewed(offer, data=None):
    engine, config, _, original = offer
    data = data or original
    review = audit.review(engine, config, data)
    return data.model_copy(
        update={"review_digest": review["review_digest"], "acknowledge_recipient_risk": True}
    )


def test_pdf_exact_bytes_headers_history_and_selection_preserved(offer):
    engine, config, ctx, original = offer
    data = reviewed(offer)
    raw = []
    with patch.object(
        gmail,
        "send",
        side_effect=lambda _, value: (
            raw.append(value) or {"message_id": "mock-offer", "thread_id": "mock-thread"}
        ),
    ) as send:
        result = audit.dispatch(engine, config, data)
        assert (
            audit.dispatch(engine, config, data.model_copy(update={"reference": uuid4()}))[
                "email_reference"
            ]
            == result["email_reference"]
        )
        send.assert_called_once()
    mime = BytesParser(policy=policy.default).parsebytes(base64.urlsafe_b64decode(raw[0]))
    files = list(mime.iter_attachments())
    assert len(files) == 1 and files[0].get_filename() == "offer.pdf"
    assert files[0].get_payload(decode=True) == original.attachment.checked[0]
    assert files[0].get_content_type() == "application/pdf"
    assert mime.get_body(preferencelist=("html",)).get_content().strip() == data.html
    assert result["attachment"] == original.attachment.metadata()
    assert (
        result["attachment"]["sha256"]
        == hashlib.sha256(files[0].get_payload(decode=True)).hexdigest()
    )
    with engine.connect() as conn:
        link = dict(
            conn.execute(
                text("SELECT * FROM jd_candidates WHERE id=:id"), {"id": ctx["jd_candidate_id"]}
            )
            .mappings()
            .one()
        )
        assert link["stage_code"] == "SELECTED" and link["joined_on"] is None
        entries = audit.history(conn, ctx["candidate_id"])
        assert entries[-1]["attachment"] == result["attachment"]
        assert "file_base64" not in json.dumps(entries)


@pytest.mark.parametrize("kind", ["missing", "other_candidate", "other_job", "bad_pdf", "path"])
def test_invalid_attachment_never_claims_or_sends(offer, kind):
    engine, config, ctx, data = offer
    original = data.attachment
    change = (
        None
        if kind == "missing"
        else original.model_copy(
            update={
                **({"candidate_id": ctx["candidate_id"] + 1} if kind == "other_candidate" else {}),
                **({"job_id": ctx["job_id"] + 1} if kind == "other_job" else {}),
                **(
                    {"file_base64": base64.b64encode(b"not a PDF").decode()}
                    if kind == "bad_pdf"
                    else {}
                ),
                **({"filename": "../offer.pdf"} if kind == "path" else {}),
            }
        )
    )
    data = data.model_copy(update={"attachment": change})
    with patch.object(gmail, "send") as send, pytest.raises(AtsError):
        audit.review(engine, config, data)
    send.assert_not_called()
    with engine.connect() as conn:
        assert audit.history(conn, ctx["candidate_id"]) == []


def test_changed_file_invalidates_review_and_reference(offer):
    engine, config, ctx, _ = offer
    data = reviewed(offer)
    changed = data.model_copy(update={"attachment": attachment(ctx, pdf_bytes("Changed offer"))})
    assert gmail.fingerprint(data, mode="live") != gmail.fingerprint(changed, mode="live")
    with patch.object(
        gmail, "send", return_value={"message_id": "mock", "thread_id": None}
    ) as send:
        audit.dispatch(engine, config, data)
        with pytest.raises(AtsError, match="reference"):
            audit.dispatch(engine, config, changed)
        changed = changed.model_copy(update={"reference": uuid4()})
        with pytest.raises(AtsError, match="Review"):
            audit.dispatch(engine, config, changed)
        send.assert_called_once()


def test_uncertain_or_history_failure_never_allows_automatic_duplicate(offer):
    engine, config, _, _ = offer
    data = reviewed(offer)
    append = audit._append

    def fail_result(conn, event, entry):
        if event == audit.RESULT:
            raise RuntimeError("Synthetic post-acceptance history failure")
        return append(conn, event, entry)

    with patch.object(
        gmail, "send", return_value={"message_id": "mock-accepted", "thread_id": None}
    ) as send:
        with patch.object(audit, "_append", side_effect=fail_result), pytest.raises(RuntimeError):
            audit.dispatch(engine, config, data)
        assert (
            audit.dispatch(engine, config, data.model_copy(update={"reference": uuid4()}))["status"]
            == "Sending"
        )
        send.assert_called_once()


def test_bounded_passive_docx_and_active_content_rejection():
    ctx = {"candidate_id": 1, "job_id": 2}
    out = BytesIO()
    with ZipFile(out, "w") as z:
        z.writestr(
            "[Content_Types].xml",
            '<Types><Override ContentType="application/vnd.openxmlformats-officedocument.'
            'wordprocessingml.document.main+xml"/></Types>',
        )
        z.writestr("word/document.xml", "<document><body>Offer</body></document>")
    doc = attachment(ctx, out.getvalue(), "offer.docx")
    assert doc.checked[0] == out.getvalue()
    assert doc.metadata()["content_type"].endswith("wordprocessingml.document")
    from types import SimpleNamespace

    data = SimpleNamespace(
        template_id="offer_letter",
        candidate_id=1,
        job_id=2,
        attachment=doc,
        subject="Synthetic offer",
        html="<p>Review attached offer</p>",
        plain="Review attached offer",
    )
    config = SimpleNamespace(gmail_mode="live", gmail_sender="sender@example.test")
    raw = gmail.message(config, data, str(uuid4()), recipient="candidate@example.test")
    mime = BytesParser(policy=policy.default).parsebytes(base64.urlsafe_b64decode(raw))
    part = list(mime.iter_attachments())[0]
    assert part.get_payload(decode=True) == out.getvalue()
    assert part.get_filename() == "offer.docx"
    assert part.get_content_type() == doc.metadata()["content_type"]
    out2 = BytesIO()
    with ZipFile(out2, "w") as z:
        with ZipFile(out) as src:
            for name in src.namelist():
                z.writestr(name, src.read(name))
        z.writestr(
            "word/_rels/document.xml.rels",
            '<Relationships><Relationship TargetMode="External" Target="https://example.test"/></Relationships>',
        )
    with pytest.raises(AtsError):
        attachment(ctx, out2.getvalue(), "offer.docx").metadata()
    with pytest.raises(AtsError):
        attachment(ctx, b"x" * (MAX_BYTES + 1)).metadata()


def test_gmail_upload_request_is_bounded_before_parsing():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from jobmitra.modules.ats_v2.router import AtsBodyLimit
    from jobmitra.modules.email_studio.offer_attachments import MAX_REQUEST

    app = FastAPI()
    app.add_middleware(
        AtsBodyLimit, max_bytes=MAX_REQUEST, json_bytes=MAX_REQUEST, prefix="/api/v12/gmail/"
    )
    with TestClient(app) as client:
        assert (
            client.post(
                "/api/v12/gmail/review",
                content=b"x" * (MAX_REQUEST + 1),
                headers={"Content-Type": "application/json"},
            ).status_code
            == 413
        )


def test_active_pdf_cannot_be_sent():
    writer = PdfWriter()
    writer.add_blank_page(width=100, height=100)
    writer.add_js("app.alert('not allowed')")
    out = BytesIO()
    writer.write(out)
    with pytest.raises(AtsError):
        attachment({"candidate_id": 1, "job_id": 2}, out.getvalue()).metadata()
