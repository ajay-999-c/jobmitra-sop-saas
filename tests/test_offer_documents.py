"""Private versioned offers and single-candidate exact-byte MIME, no real Gmail."""

import base64
import hashlib
from email import policy
from email.parser import BytesParser
from unittest.mock import patch
from uuid import uuid4

import pytest
import test_offer_letter as fixtures
from sqlalchemy import text
from test_onboarding_schema import install

from jobmitra.modules.ats_v2 import mou_documents
from jobmitra.modules.ats_v2 import offer_documents as docs
from jobmitra.modules.ats_v2.common import AtsError
from jobmitra.modules.ats_v2.request_receipts import request_key, set_key
from jobmitra.modules.email_studio import gmail_history as audit
from jobmitra.modules.email_studio import gmail_service as gmail

offer, multi, fixture_store, live, settings = (
    fixtures.offer,
    fixtures.multi,
    fixtures.fixture_store,
    fixtures.live,
    fixtures.settings,
)
store, v2, pg_store = fixtures.store, fixtures.v2, fixtures.pg_store


@pytest.fixture(autouse=True)
def private_document_root(offer, tmp_path):
    offer[1].unified_v12_proposals_enabled = True
    offer[1].unified_v12_proposal_storage_root = tmp_path / "private-offers"


def invoke(fn, engine, ctx, data, *args):
    token = set_key(str(data.idempotency_key))
    try:
        return fn(engine, ctx["job_id"], ctx["candidate_id"], *args, data, "LOCAL_DEVELOPMENT")
    finally:
        request_key.reset(token)


def save(offer):
    engine, config, ctx, draft = offer
    install(engine)
    expected = mou_documents.context(engine, ctx["job_id"], ctx["candidate_id"])["expected_context"]
    data = docs.Upload(
        idempotency_key=uuid4(),
        expected_context=expected,
        attachment=draft.attachment,
        reviewed=True,
    )
    root = mou_documents.ready(config)
    token = set_key(str(data.idempotency_key))
    try:
        row = docs.upload(
            engine, ctx["job_id"], ctx["candidate_id"], data, "LOCAL_DEVELOPMENT", root
        )
        assert (
            docs.upload(engine, ctx["job_id"], ctx["candidate_id"], data, "LOCAL_DEVELOPMENT", root)
            == row
        )
    finally:
        request_key.reset(token)
    return row, expected, root


def test_versioned_offer_mime_and_ambiguous_send_protection(offer):
    engine, config, ctx, draft = offer
    row, expected, root = save(offer)
    data = draft.model_copy(update={"attachment": None, "offer_document_id": row["id"]})
    review = audit.review(engine, config, data)
    assert review["attachment"]["sha256"] == hashlib.sha256(draft.attachment.checked[0]).hexdigest()
    data = data.model_copy(
        update={"review_digest": review["review_digest"], "acknowledge_recipient_risk": True}
    )
    raw = []
    with patch.object(
        gmail,
        "send",
        side_effect=lambda _, value: (
            raw.append(value) or {"message_id": "mock-offer", "thread_id": "mock-thread"}
        ),
    ) as send:
        first = audit.dispatch(engine, config, data)
        again = audit.dispatch(
            engine,
            config,
            data.model_copy(update={"reference": uuid4(), "subject": "Edited subject"}),
        )
        assert first["email_reference"] == again["email_reference"]
        send.assert_called_once()
    mime = BytesParser(policy=policy.default).parsebytes(base64.urlsafe_b64decode(raw[0]))
    files = list(mime.iter_attachments())
    assert files[0].get_payload(decode=True) == draft.attachment.checked[0]
    assert (
        docs.history(engine, ctx["job_id"], ctx["candidate_id"])["items"][0]["status"]
        == "Offer Letter sent"
    )
    with pytest.raises(AtsError, match="email attempt"):
        invoke(
            docs.remove,
            engine,
            ctx,
            docs.Remove(
                idempotency_key=uuid4(),
                expected_context=expected,
                confirmed=True,
                note="Preserve immutable original",
            ),
            row["id"],
        )
    with engine.connect() as conn:
        assert (
            conn.scalar(
                text("SELECT selection_outcome FROM jd_candidates WHERE id=:id"),
                {"id": ctx["jd_candidate_id"]},
            )
            == "PENDING_JOINING"
        )


def test_remove_preserves_bytes_and_previous_version_is_not_sendable(offer):
    engine, config, ctx, draft = offer
    row, expected, root = save(offer)
    data = docs.Remove(
        idempotency_key=uuid4(),
        expected_context=expected,
        confirmed=True,
        note="Incorrect synthetic draft",
    )
    invoke(docs.remove, engine, ctx, data, row["id"])
    invoke(docs.remove, engine, ctx, data, row["id"])
    with engine.connect() as conn:
        assert (
            docs.read(conn, root, ctx["job_id"], ctx["candidate_id"], row["id"])[1]
            == draft.attachment.checked[0]
        )
        with pytest.raises(AtsError, match="replaced or removed"):
            docs.read(conn, root, ctx["job_id"], ctx["candidate_id"], row["id"], sending=True)
    assert docs.history(engine, ctx["job_id"], ctx["candidate_id"])["items"][0]["removal_id"]


def test_offer_attachment_rejects_extra_recipient_and_cross_membership(offer):
    engine, config, ctx, draft = offer
    row, _, root = save(offer)
    data = draft.model_copy(update={"attachment": None, "offer_document_id": row["id"]})
    from jobmitra.modules.email_studio.gmail_recipients import Recipient

    with pytest.raises(AtsError, match="exclusively"):
        audit.review(
            engine,
            config,
            data.model_copy(
                update={
                    "recipients": [
                        *data.recipients,
                        Recipient(email="other@example.test", source="manual"),
                    ]
                }
            ),
        )
    with engine.connect() as conn:
        with pytest.raises(AtsError):
            docs.read(conn, root, ctx["job_id"] + 999, ctx["candidate_id"], row["id"])


def test_replacement_retains_old_bytes_and_tamper_fails_closed(offer):
    engine, config, ctx, draft = offer
    row, expected, root = save(offer)
    replacement = docs.Upload(
        idempotency_key=uuid4(),
        expected_context=expected,
        attachment=fixtures.attachment(ctx, fixtures.pdf_bytes("Synthetic revision 2")),
        reviewed=True,
    )
    token = set_key(str(replacement.idempotency_key))
    try:
        new = docs.upload(
            engine, ctx["job_id"], ctx["candidate_id"], replacement, "LOCAL_DEVELOPMENT", root
        )
    finally:
        request_key.reset(token)
    assert new["version"] == 2 and new["id"] != row["id"]
    with engine.connect() as conn:
        assert (
            docs.read(conn, root, ctx["job_id"], ctx["candidate_id"], row["id"])[1]
            == draft.attachment.checked[0]
        )
        with pytest.raises(AtsError, match="replaced or removed"):
            docs.read(conn, root, ctx["job_id"], ctx["candidate_id"], row["id"], sending=True)
        from jobmitra.modules.ats_v2 import proposal_storage

        with patch.object(proposal_storage, "read", return_value=b"tampered synthetic file"):
            with pytest.raises(AtsError, match="checksum"):
                docs.read(conn, root, ctx["job_id"], ctx["candidate_id"], new["id"])


def test_fresh_request_key_retry_preserves_one_version_and_one_upload_activity(offer):
    engine, _, ctx, draft = offer
    row, expected, root = save(offer)
    upload = docs.Upload(
        idempotency_key=uuid4(),
        expected_context=expected,
        attachment=draft.attachment,
        reviewed=True,
    )
    token = set_key(str(upload.idempotency_key))
    try:
        again = docs.upload(
            engine, ctx["job_id"], ctx["candidate_id"], upload, "LOCAL_DEVELOPMENT", root
        )
    finally:
        request_key.reset(token)
    assert again == row
    with engine.connect() as conn:
        assert conn.scalar(text("SELECT count(*) FROM onboarding_offer_documents")) == 1
        assert (
            conn.scalar(
                text(
                    "SELECT count(*) FROM recruitment_events WHERE event_type='OFFER_PDF_UPLOADED'"
                )
            )
            == 1
        )


def test_reupload_of_removed_bytes_creates_new_preserved_version(offer):
    engine, _, ctx, draft = offer
    row, expected, root = save(offer)
    invoke(
        docs.remove,
        engine,
        ctx,
        docs.Remove(
            idempotency_key=uuid4(),
            expected_context=expected,
            confirmed=True,
            note="Synthetic wrong active draft",
        ),
        row["id"],
    )
    upload = docs.Upload(
        idempotency_key=uuid4(),
        expected_context=expected,
        attachment=draft.attachment,
        reviewed=True,
    )
    token = set_key(str(upload.idempotency_key))
    try:
        restored = docs.upload(
            engine, ctx["job_id"], ctx["candidate_id"], upload, "LOCAL_DEVELOPMENT", root
        )
    finally:
        request_key.reset(token)
    assert restored["version"] == 2 and restored["id"] != row["id"]
    with engine.connect() as conn:
        assert (
            docs.read(conn, root, ctx["job_id"], ctx["candidate_id"], row["id"])[1]
            == docs.read(conn, root, ctx["job_id"], ctx["candidate_id"], restored["id"])[1]
        )
