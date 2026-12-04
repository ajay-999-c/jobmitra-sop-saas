"""Finalized multi-recipient sends on disposable stores and mocked Gmail only."""

import base64
from concurrent.futures import ThreadPoolExecutor
from email import policy
from email.parser import BytesParser
from unittest.mock import patch
from uuid import uuid4

import pytest
import test_gmail_live as legacy
from pydantic import ValidationError
from sqlalchemy import text
from test_unified_v12 import store, v2  # noqa: F401
from test_v12_postgres_backend import pg_store  # noqa: F401

from jobmitra.modules.ats_v2 import candidates, jobs, unified
from jobmitra.modules.ats_v2.candidate_schemas import CandidateCreate
from jobmitra.modules.ats_v2.common import AtsError
from jobmitra.modules.ats_v2.companies import CompanyGateway
from jobmitra.modules.ats_v2.database import transaction
from jobmitra.modules.ats_v2.schemas import JobCreate
from jobmitra.modules.email_studio import gmail_history as audit
from jobmitra.modules.email_studio import gmail_recipients as recipients
from jobmitra.modules.email_studio import gmail_service as gmail

fixture_store = legacy.fixture_store
live = legacy.live
records = legacy.records
settings = legacy.settings


@pytest.fixture
def multi(fixture_store, live):
    engine, company, contact, *_ = fixture_store
    second = str(uuid4())
    with transaction(engine) as conn:
        import json

        contacts = [
            {
                "id": contact,
                "contact_name": "Synthetic HR",
                "email": "hr@example.test",
                "phone_numbers": [],
                "is_primary_email": True,
            },
            {
                "id": second,
                "contact_name": "Synthetic Manager",
                "email": "manager@example.test",
                "phone_numbers": [],
            },
        ]
        conn.execute(
            text("UPDATE companies SET contacts_json=:contacts WHERE id=:id"),
            {"contacts": json.dumps(contacts), "id": company},
        )
    person = candidates.create_candidate(
        engine,
        CandidateCreate(
            full_name="Synthetic Email Candidate",
            email="multicandidate@example.test",
            job_title="Engineer",
        ),
    )
    job = jobs.create_job(
        engine,
        JobCreate(
            company_id=company,
            title="Explicit Synthetic JD",
            target_date=unified.office_today(),
            status="ACTIVE",
            location="Test City",
        ),
        CompanyGateway(engine),
    )
    jobs.attach_contact(engine, job["id"], person["id"])
    with engine.connect() as conn:
        ctx = recipients.snapshot(conn, live, person["id"], job["id"])
    return engine, live, ctx, contacts


def draft(multi, rows=None, template="screening_completed"):
    engine, settings, ctx, _ = multi
    data = audit.SendInput(
        reference=uuid4(),
        candidate_id=ctx["candidate_id"],
        job_id=ctx["job_id"],
        company_id=ctx["company_id"],
        template_id=template,
        intended_recipient="multicandidate@example.test",
        actual_recipient="multicandidate@example.test",
        subject="Reviewed synthetic email",
        html="<p>Hello synthetic candidate</p>",
        plain="Hello synthetic candidate",
        draft_context=ctx["draft_context"],
        context_fields={
            k: ctx[k] for k in ["candidate_name", "company_name", "job_title", "location"]
        },
        recipients=rows
        if rows is not None
        else [
            {
                "type": "TO",
                "name": ctx["candidate_name"],
                "email": ctx["candidate_email"],
                "source": "candidate",
            }
        ],
    )
    review = audit.review(engine, settings, data)
    return data.model_copy(
        update={"review_digest": review["review_digest"], "acknowledge_recipient_risk": True}
    )


def contact_row(contact, kind="TO"):
    return {
        "type": kind,
        "name": contact["contact_name"],
        "email": contact["email"],
        "source": "company_contact",
        "contact_id": contact["id"],
    }


def decode(raw):
    return BytesParser(policy=policy.default).parsebytes(base64.urlsafe_b64decode(raw))


def test_one_mime_request_headers_unicode_history_and_original_records(multi):
    engine, settings, ctx, contacts = multi
    rows = [
        dict(
            type="TO", name="Synthetic Candidate", email=ctx["candidate_email"], source="candidate"
        ),
        contact_row(contacts[0], "CC"),
        contact_row(contacts[1], "BCC"),
        dict(
            type="TO", name="Reviewed résumé contact", email="manual@example.test", source="manual"
        ),
    ]
    data = draft(multi, rows)
    before = records(engine)

    def accepted(_, raw):
        message = decode(raw)
        assert [a.addr_spec for a in message["To"].addresses] == [
            "multicandidate@example.test",
            "manual@example.test",
        ]
        assert message["To"].addresses[1].display_name == "Reviewed résumé contact"
        assert message["Cc"].addresses[0].addr_spec == "hr@example.test"
        assert message["Bcc"].addresses[0].addr_spec == "manager@example.test"
        assert message.get_body(preferencelist=("plain",)).get_content().strip() == data.plain
        assert message.get_body(preferencelist=("html",)).get_content().strip() == data.html
        return {"message_id": "mock-multi-accepted", "thread_id": "mock-thread"}

    with patch.object(gmail, "send", side_effect=accepted) as sending:
        result = audit.dispatch(engine, settings, data)
        assert result["gmail_message_id"] == "mock-multi-accepted"
        assert [r["type"] for r in result["recipients"]] == ["TO", "CC", "BCC", "TO"]
        assert result["company_id"] == ctx["company_id"] and result["job_id"] == ctx["job_id"]
        assert result["sent_at"] and result["status"] == "Accepted by Gmail"
        assert (
            audit.dispatch(engine, settings, data)["email_reference"] == result["email_reference"]
        )
        reordered = data.model_copy(
            update={"reference": uuid4(), "recipients": list(reversed(data.recipients))}
        )
        assert (
            audit.dispatch(engine, settings, reordered)["email_reference"]
            == result["email_reference"]
        )
        annotated = data.model_copy(
            update={
                "reference": uuid4(),
                "recipients": [
                    r.model_copy(update={"source": "manual", "contact_id": None})
                    for r in data.recipients
                ],
            }
        )
        assert (
            audit.dispatch(engine, settings, annotated)["email_reference"]
            == result["email_reference"]
        )
        sending.assert_called_once()
    assert records(engine) == before
    with engine.connect() as conn:
        assert len(audit.history(conn)) == 1
        assert audit.history(conn)[0]["recipients"] == result["recipients"]


@pytest.mark.parametrize("template", sorted(audit.TEMPLATES - {"offer_letter", "mou", "document_request"}))
def test_every_existing_template_supports_reviewed_defaults_without_template_changes(
    multi, template
):
    rows = [contact_row(multi[3][0])] if template in recipients.COMPANY_TEMPLATES else None
    data = draft(multi, rows, template)
    with patch.object(
        gmail, "send", return_value={"message_id": "mock-template", "thread_id": None}
    ) as send:
        assert audit.dispatch(multi[0], multi[1], data)["template_id"] == template
        send.assert_called_once()


@pytest.mark.parametrize(
    "change",
    [
        "duplicate",
        "invalid",
        "foreign_contact",
        "spoof_candidate",
        "company",
        "stale",
        "missing_review",
        "unacknowledged",
        "changed_html",
        "no_to",
    ],
)
def test_unreviewed_invalid_stale_or_foreign_recipients_never_send_or_claim(multi, change):
    engine, settings, _, contacts = multi
    rows = [
        contact_row(contacts[0]),
        dict(type="CC", name="Manual", email="manual@example.test", source="manual"),
    ]
    data = draft(multi, rows, "f2f_company")
    raw = data.model_dump(mode="json")
    if change == "duplicate":
        raw["recipients"].append({**rows[0], "type": "BCC"})
    elif change == "invalid":
        raw["recipients"][1]["email"] = "bad\r\nBcc:evil@example.test"
    elif change == "foreign_contact":
        raw["recipients"][0]["contact_id"] = str(uuid4())
    elif change == "spoof_candidate":
        raw["recipients"][0].update(source="candidate", contact_id=None)
    elif change == "company":
        raw["company_id"] = str(uuid4())
    elif change == "stale":
        raw["draft_context"] = "outdated"
    elif change == "missing_review":
        raw["review_digest"] = None
    elif change == "unacknowledged":
        raw["acknowledge_recipient_risk"] = False
    elif change == "changed_html":
        raw["html"] = "<p>Different content</p>"
    elif change == "no_to":
        for row in raw["recipients"]:
            row["type"] = "BCC"
    with (
        patch.object(gmail, "send") as send,
        pytest.raises((AtsError, gmail.GmailError, ValidationError)),
    ):
        audit.dispatch(engine, settings, audit.SendInput(**raw))
    send.assert_not_called()
    with engine.connect() as conn:
        assert not audit.history(conn)


def test_confidentiality_warnings_and_manual_edits_do_not_update_masters(multi):
    engine, settings, _, contacts = multi
    data = draft(multi, [contact_row(contacts[0])], "not_selected")
    review = audit.review(engine, settings, data)
    assert any("candidate-only" in warning for warning in review["warnings"])
    before = records(engine)
    changed = data.model_dump(mode="json")
    changed["recipients"][0].update(
        source="manual", contact_id=None, name="Edited draft name", email="edited@example.test"
    )
    revised = audit.SendInput(**changed)
    new = audit.review(engine, settings, revised)
    assert new["review_digest"] != review["review_digest"]
    assert any("not verified master contacts" in warning for warning in new["warnings"])
    assert records(engine) == before


def test_canonical_context_uses_explicit_jd_for_candidate_with_multiple_memberships(multi):
    engine, settings, ctx, _ = multi
    new_company = unified.create_company(
        engine,
        unified.CompanyCreate(
            company_name="Other Synthetic Client",
            actor_name="Synthetic fixture",
            idempotency_key=uuid4(),
        ),
        "OPERATOR_TOKEN",
    )
    job = jobs.create_job(
        engine,
        JobCreate(
            company_id=new_company["id"],
            title="Other Explicit JD",
            target_date=unified.office_today(),
            status="ACTIVE",
        ),
        CompanyGateway(engine),
    )
    jobs.attach_contact(engine, job["id"], ctx["candidate_id"])
    for job_id, company_name, title in [
        (ctx["job_id"], ctx["company_name"], ctx["job_title"]),
        (job["id"], "Other Synthetic Client", "Other Explicit JD"),
    ]:
        result = unified.email_context(
            engine, ctx["candidate_id"], job_id, "CANDIDATE", template_id="interview_scheduled"
        )
        assert result["company_name"] == company_name and result["job_title"] == title
        assert result["company_disclosed"] is True
        hidden = unified.email_context(
            engine, ctx["candidate_id"], job_id, "CANDIDATE", template_id="not_selected"
        )
        assert hidden["company_name"] is None and hidden["contacts"] == []


def test_history_failure_after_acceptance_keeps_durable_claim_and_prevents_duplicate(multi):
    data = draft(multi, [contact_row(multi[3][0])], "f2f_company")
    append = audit._append

    def fail(conn, kind, entry):
        if kind == audit.RESULT:
            raise RuntimeError("Mock history failure after acceptance")
        append(conn, kind, entry)

    with patch.object(
        gmail, "send", return_value={"message_id": "mock-accepted", "thread_id": None}
    ) as send:
        with patch.object(audit, "_append", side_effect=fail), pytest.raises(RuntimeError):
            audit.dispatch(multi[0], multi[1], data)
        retry = audit.dispatch(multi[0], multi[1], data.model_copy(update={"reference": uuid4()}))
        assert retry["status"] == "Sending"
        send.assert_called_once()


def test_legacy_single_send_is_not_resent_by_new_recipient_editor(multi):
    data = draft(multi)
    old = data.model_copy(
        update={
            "recipients": None,
            "context_fields": {},
            "draft_context": None,
            "recipient_context": None,
        }
    )
    with multi[0].connect() as conn:
        token = audit.recipient_context(conn, multi[1], data.candidate_id)["recipient_context"]
    old = old.model_copy(update={"recipient_context": token})
    with patch.object(
        gmail, "send", return_value={"message_id": "mock-legacy", "thread_id": None}
    ) as send:
        first = audit.dispatch(multi[0], multi[1], old)
        assert (
            audit.dispatch(multi[0], multi[1], data)["email_reference"] == first["email_reference"]
        )
        send.assert_called_once()


def test_concurrent_multi_claims_one_gmail_call(multi):
    data = draft(
        multi, [contact_row(multi[3][0]), contact_row(multi[3][1], "CC")], "candidate_submission"
    )
    with patch.object(
        gmail, "send", return_value={"message_id": "mock-concurrent", "thread_id": None}
    ) as send:
        with ThreadPoolExecutor(max_workers=3) as pool:
            results = list(
                pool.map(
                    lambda _: audit.dispatch(
                        multi[0], multi[1], data.model_copy(update={"reference": uuid4()})
                    ),
                    range(3),
                )
            )
        assert len({r["email_reference"] for r in results}) == 1
        send.assert_called_once()


@pytest.mark.parametrize("gmail_state", ["enabled", "disabled", "misconfigured"])
def test_review_api_preserves_origin_loopback_authorization_and_recipient_context(
    multi, request, monkeypatch, gmail_state
):
    from pathlib import Path
    from unittest.mock import Mock

    from fastapi.testclient import TestClient

    from jobmitra.main import create_app

    engine, config, ctx, _ = multi
    if engine.dialect.name == "postgresql":
        pg_config = request.getfixturevalue("pg_store")[1]
        config = config.model_copy(
            update={
                key: getattr(pg_config, key)
                for key in [
                    "db_host",
                    "db_port",
                    "db_name",
                    "db_user",
                    "db_password",
                    "db_sslmode",
                    "v12_backend",
                    "v12_postgres_development",
                    "v12_postgres_schema",
                ]
            }
        )
    else:
        config = config.model_copy(update={"ats_v2_database": Path(engine.url.database)})
    if gmail_state == "disabled":
        config = config.model_copy(update={"gmail_enabled": False})
    elif gmail_state == "misconfigured":
        config = config.model_copy(update={"gmail_deployment": "unsupported"})
    monkeypatch.setattr("jobmitra.core.local_v12.validate_direct_editing", lambda _: None)
    with (
        patch("jobmitra.main.build_engine", return_value=Mock()),
        TestClient(
            create_app(config), base_url="http://127.0.0.1", client=("127.0.0.1", 40000)
        ) as client,
    ):
        url = f"/api/v12/gmail/draft-context/{ctx['candidate_id']}?job_id={ctx['job_id']}"
        draft_url = url.replace("gmail/draft-context", "email-draft-context")
        with patch.object(gmail, "credentials", side_effect=AssertionError("OAuth not needed")):
            read = client.get(draft_url)
            assert read.status_code == 200, read.text
            assert read.json()["draft_context"] == ctx["draft_context"]
            assert read.json()["company_id"] == ctx["company_id"]
            assert read.json()["contacts"] == ctx["contacts"]
        if gmail_state != "enabled":
            assert client.get(url).status_code == 403
            headers = {"Origin": "http://127.0.0.1", "X-Jobmitra-UI": "1"}
            with patch.object(gmail, "send") as transport:
                for action in ["review", "send"]:
                    assert client.post(
                        "/api/v12/gmail/" + action,
                        json=draft(multi).model_dump(mode="json"),
                        headers=headers,
                    ).status_code == 403
                transport.assert_not_called()
            return
        assert client.get(url).json()["draft_context"] == ctx["draft_context"]
        assert client.get(url, headers={"X-Forwarded-For": "127.0.0.1"}).status_code == 403
        data = draft(multi)
        payload = data.model_dump(mode="json")
        assert client.post("/api/v12/gmail/review", json=payload).status_code == 403
        headers = {
            "Origin": "http://127.0.0.1",
            "X-Jobmitra-UI": "1",
            "Idempotency-Key": str(data.reference),
        }
        invalid = {**payload, "recipients": [{"source": "manual", "email": "invalid"}]}
        assert (
            client.post("/api/v12/gmail/review", json=invalid, headers=headers).status_code == 422
        )
        with patch.object(gmail, "send") as send:
            review = client.post("/api/v12/gmail/review", json=payload, headers=headers)
            assert review.status_code == 200, review.text
            assert review.json()["review_digest"] == data.review_digest
            send.assert_not_called()
