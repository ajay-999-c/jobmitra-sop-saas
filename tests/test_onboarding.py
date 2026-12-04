"""Onboarding uses synthetic memberships, explicit dates and mocked Gmail."""

from unittest.mock import patch
from uuid import uuid4

import pytest
import test_offer_letter as fixtures
from pydantic import ValidationError
from sqlalchemy import text

from jobmitra.modules.ats_v2 import onboarding, unified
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


def invoke(engine, ctx, data):
    token = set_key(str(data.idempotency_key))
    try:
        return onboarding.act(engine, ctx["job_id"], ctx["candidate_id"], data, "LOCAL_DEVELOPMENT")
    finally:
        request_key.reset(token)


def test_continue_records_activity_but_not_selection_or_email_completion(offer):
    engine, _, ctx, _ = offer
    before = onboarding.state(engine, ctx["job_id"], ctx["candidate_id"])
    action = onboarding.Action(
        idempotency_key=uuid4(),
        expected_context=before["expected_context"],
        action="STEP",
        step=2,
        confirmed=True,
    )
    assert invoke(engine, ctx, action) == invoke(engine, ctx, action)
    after = onboarding.state(engine, ctx["job_id"], ctx["candidate_id"])
    assert after["step"] == 2 and after["completed"] == [False] * 4
    assert after["selection_outcome"] == "PENDING_JOINING" and after["joined_on"] is None
    with engine.connect() as conn:
        assert (
            conn.scalar(
                text(
                    "SELECT count(*) FROM recruitment_events "
                    "WHERE event_type='ONBOARDING_STEP_OPENED'"
                )
            )
            == 1
        )


@pytest.mark.parametrize("reason", onboarding.REASONS)
def test_not_joined_preserves_selection_and_other_memberships(offer, reason):
    engine, _, ctx, _ = offer
    before = onboarding.state(engine, ctx["job_id"], ctx["candidate_id"])
    action = onboarding.Action(
        idempotency_key=uuid4(),
        expected_context=before["expected_context"],
        action="NOT_JOINED",
        reason=reason,
        explanation="Synthetic explicit reason" if reason == "Other" else "",
        note="Internal only",
        confirmed=True,
    )
    invoke(engine, ctx, action)
    invoke(engine, ctx, action)
    after = onboarding.state(engine, ctx["job_id"], ctx["candidate_id"])
    assert after["selection_outcome"] == "NOT_JOINED" and not after["active"]
    assert after["selected_on"] == before["selected_on"] and after["joined_on"] is None
    with engine.connect() as conn:
        assert (
            conn.scalar(
                text("SELECT count(*) FROM recruitment_events WHERE event_type='COMPANY_SELECTED'")
            )
            == 1
        )
        assert not audit.history(conn, ctx["candidate_id"])
        assert (
            conn.scalar(
                text(
                    "SELECT count(*) FROM jd_candidates WHERE selection_outcome='JOINED_CONFIRMED'"
                )
            )
            == 0
        )


def test_actual_joining_date_required_and_repeat_confirmation_safe(offer):
    engine, _, ctx, _ = offer
    fields = dict(
        action="JOIN",
        actor_name="Synthetic employee",
        confirmation_evidence="Employee confirmation",
        idempotency_key=uuid4(),
    )
    with pytest.raises(ValidationError, match="actual joining date"):
        unified.Action(**fields)
    data = unified.Action(**fields, effective_on=unified.office_today())
    first = unified.outcome(
        engine, ctx["job_id"], ctx["jd_candidate_id"], data, "LOCAL_DEVELOPMENT"
    )
    again = unified.outcome(
        engine, ctx["job_id"], ctx["jd_candidate_id"], data, "LOCAL_DEVELOPMENT"
    )
    assert first["joined_on"] == again["joined_on"] == data.effective_on.isoformat()
    with engine.connect() as conn:
        assert (
            conn.scalar(
                text("SELECT count(*) FROM recruitment_events WHERE event_type='JOINING_CONFIRMED'")
            )
            == 1
        )


def test_document_request_completes_only_after_gmail_acceptance(offer):
    engine, config, ctx, original = offer
    data = original.model_copy(update={"template_id": "document_request", "attachment": None})
    from html import escape

    content = "".join(
        "<p>" + escape(group) + "</p>"
        for group in dict.fromkeys(d[0] for d in onboarding.DOCUMENTS)
    )
    content += (
        "<ol>"
        + "".join(
            "<li>" + escape(d[1]) + (" — If applicable" if d[2] else "") + "</li>"
            for d in onboarding.DOCUMENTS
        )
        + "</ol>"
    )
    data = data.model_copy(update={"html": content, "plain": content})
    review = audit.review(engine, config, data)
    data = data.model_copy(
        update={"review_digest": review["review_digest"], "acknowledge_recipient_risk": True}
    )
    assert not onboarding.state(engine, ctx["job_id"], ctx["candidate_id"])["completed"][1]
    with patch.object(
        gmail, "send", return_value={"message_id": "mock-documents", "thread_id": "mock-thread"}
    ) as send:
        assert audit.dispatch(engine, config, data)["status"] == "Accepted by Gmail"
        assert onboarding.state(engine, ctx["job_id"], ctx["candidate_id"])["completed"][1]
        audit.dispatch(engine, config, data)
        send.assert_called_once()


def test_other_closure_reason_needs_explanation():
    with pytest.raises(ValidationError, match="explain Other"):
        onboarding.Action(
            idempotency_key=uuid4(),
            expected_context="a" * 64,
            action="NOT_JOINED",
            reason="Other",
            confirmed=True,
        )


def test_document_list_requires_exact_entries_and_applicability():
    from html import escape

    from jobmitra.modules.ats_v2.common import AtsError

    valid = "".join(
        "<h3>" + escape(g) + "</h3>" for g in dict.fromkeys(d[0] for d in onboarding.DOCUMENTS)
    )
    valid += (
        "<ol>"
        + "".join(
            "<li>" + escape(d[1]) + (" — If applicable" if d[2] else "") + "</li>"
            for d in onboarding.DOCUMENTS
        )
        + "</ol>"
    )
    onboarding.check_document_list(valid)
    for altered in [
        valid.replace("PAN Card", "Missing"),
        valid.replace(" — If applicable", ""),
        valid + "<li>Unapproved extra</li>",
    ]:
        with pytest.raises(AtsError):
            onboarding.check_document_list(altered)
