"""Offline examples and explicit disposable PostgreSQL restore integration checks."""

import hashlib
import io
import json
import os
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4
from zipfile import ZipFile

import pytest
from sqlalchemy import text

from jobmitra.modules.ats_v2 import postgres
from jobmitra.modules.ats_v2.common import AtsError
from jobmitra.modules.ats_v2.intake import document, extraction, matching, queue, review
from jobmitra.modules.ats_v2.intake.source import Inbox

MAIL = "fixture@inbox.test"


def message(**kw):
    return dict(
        {
            "sender": "alex@candidate.test",
            "sender_name": "Alex Example",
            "body": "I am applying for this role",
            "subject": "Application for Accountant",
            "reply_to": "",
            "files": [],
            "received": 1797480000000,
            "gmail_id": "a",
        },
        **kw,
    )


def draft(m, contacts=None):
    return next(extraction.applications(None, m, contacts or set(), 1000000))


@pytest.mark.parametrize(
    "subject,body,category",
    [
        ("Application for developer", "Hello", "DIRECT_APPLICATION"),
        ("Following up", "Status of my application", "CANDIDATE_FOLLOW_UP"),
        ("Revised CV", "Please review", "RESUME_UPDATE"),
        ("Our service", "Unsubscribe", "PROMOTIONAL"),
        ("New opening", "Job description attached", "COMPANY_COMMUNICATION"),
        ("Question", "Hello", "UNCLASSIFIED"),
    ],
)
def test_categories(subject, body, category):
    assert draft(message(subject=subject, body=body))["category"] == category


def test_foundit_and_unverified_portal():
    m = message(
        sender="alerts@foundit.in",
        subject="Alex Example applied | Analyst - interview | Analyst position",
        body="Candidate has applied for the role\nDear Applicant\nSkills: employer copy",
        reply_to="a@candidate.test",
    )
    item = draft(m)
    assert item["fields"] == {
        "email": "a@candidate.test",
        "applied_role": "Analyst",
        "full_name": "Alex Example",
    }
    m.update(
        sender="support@naukri.com",
        reply_to="support@naukri.com",
        body="New application\nMobile: 9876543210",
    )
    generic = draft(m)
    assert generic["source"] == "Naukri" and "email" not in generic["fields"]
    m.update(subject="News", body="Information")
    assert draft(m)["category"] == "UNCLASSIFIED"


def test_forward_and_compensation():
    m = message(
        subject="Fwd: Application for Analyst",
        body="""----- Forwarded message -----
From: Hiring Desk <team@agency.test>
Name: Alex Example
Mobile: 9876543210
Email: candidate@person.test
Current CTC: 5 LPA
Expected salary: 50000 monthly
Experience: 3 years 6 months
Regards
recruiter@agency.test""",
    )
    f = draft(m)["fields"]
    assert f["email"] == "candidate@person.test" and f["phone"] == "919876543210"
    assert f["current_salary_period"] == "ANNUAL" and f["current_salary_inr"] == 500000
    assert f["expected_salary_period"] == "MONTHLY" and f["experience_years"] == 3.5


def test_score_unknowns_and_aliases():
    item = draft(message())
    j = dict(
        id=1,
        title="Accounts Executive",
        title_key="accounts executive",
        jd_code="JD-990",
        company_name="Fixture",
        required={"ms excel": "Excel"},
        location="Pune",
        salary_basis="CTC",
        salary_period="ANNUAL",
        salary_max_inr=600000,
        qualification="BCom",
        experience_min=1,
        experience_max=3,
    )
    result = matching.score(item, j)
    assert result["score"] == 24 and result["coverage"] == 30
    assert result["factors"]["experience"] is None and result["factors"]["salary"] is None
    item["fields"].update(
        skills=["Microsoft Excel"],
        experience_years=5,
        expected_salary_inr=55000,
        expected_salary_period="MONTHLY",
    )
    result = matching.score(item, j)
    assert result["matched"] == ["Excel"] and result["conflicts"] == ["experience", "salary"]
    item["context"] = "Applied to JD-990"
    assert matching.score(item, j)["exact_reference"]


def docx(name, email):
    output = io.BytesIO()
    with ZipFile(output, "w") as z:
        z.writestr(
            "[Content_Types].xml",
            '<Types><Override ContentType="application/vnd.openxmlformats-'
            'officedocument.wordprocessingml.document.main+xml"/></Types>',
        )
        paragraphs = "".join(
            "<w:p><w:r><w:t>" + line + "</w:t></w:r></w:p>"
            for line in (
                "Resume",
                f"Name: {name}",
                f"Email: {email}",
                "Skills: Excel, Tally",
                "Experience: 3 years",
                "Location: Pune",
            )
        )
        z.writestr(
            "word/document.xml",
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>'
            + paragraphs
            + "</w:body></w:document>",
        )
    return output.getvalue()


def fixture(root, messages):
    root.mkdir(parents=True, exist_ok=True)
    (root / "mailbox.json").write_text(json.dumps({"mailbox": MAIL}))
    db = sqlite3.connect(root / "inbox.sqlite3")
    db.executescript("""CREATE TABLE gmail_messages(id INTEGER PRIMARY KEY,mailbox,gmail_id,
        subject,sender,
        sender_name,reply_to,received,thread_id,message_id,body_path,html_path);
        CREATE TABLE gmail_attachments(id INTEGER PRIMARY KEY,email_id,filename,
        extension,size,sha256,
        status,validation,inline,path);""")
    for index, m in enumerate(messages, 1):
        folder = root / "emails" / str(index)
        folder.mkdir(parents=True)
        (folder / "body.txt").write_text(m["body"])
        db.execute(
            "INSERT INTO gmail_messages VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                index,
                MAIL,
                m["gmail_id"],
                m["subject"],
                m["sender"],
                m["sender_name"],
                m["reply_to"],
                m["received"] - index,
                "thread",
                "msg",
                f"emails/{index}/body.txt",
                None,
            ),
        )
        for n, data in enumerate(m["files"]):
            file = folder / f"Resume{n}.docx"
            file.write_bytes(data)
            db.execute(
                "INSERT INTO gmail_attachments VALUES(NULL,?,?,?,?,?,?,?,?,?)",
                (
                    index,
                    file.name,
                    "docx",
                    len(data),
                    hashlib.sha256(data).hexdigest(),
                    "saved",
                    "validated",
                    0,
                    file.relative_to(root).as_posix(),
                ),
            )
    db.commit()
    db.close()
    return Inbox(root)


def test_multiple_and_quarantine(tmp_path):
    m = message(
        body="",
        subject="",
        files=[docx("Alex Example", "a@x.test"), docx("Lee Example", "b@x.test")],
    )
    box = fixture(tmp_path.resolve(), [m])
    stored = box.message("a")
    items = list(extraction.applications(box, stored, set(), 1000000))
    assert len(items) == 2 and all(i["multiple"] for i in items)
    assert {i["fields"]["email"] for i in items} == {"a@x.test", "b@x.test"}
    f = stored["files"][0]
    f["status"] = "quarantined"
    assert document.parse(box, "a", f, 1000000) == ("QUARANTINED", "")
    f["status"] = "saved"
    f["sha256"] = "bad"
    with pytest.raises(AtsError):
        box.attachment("a", f, 1000000)


def restore_settings(root):
    from jobmitra.core.config import Settings

    socket = os.getenv("INTAKE_TEST_SOCKET", "")
    if not socket:
        pytest.skip("Requires the disposable intake_test restore")
    assert socket.startswith("/private/tmp/jobmitra-intake-qa-")
    return Settings(
        _env_file=None,
        db_host=socket,
        db_port=54832,
        db_name="intake_test",
        db_user="intake_test",
        db_password="",
        db_sslmode="disable",
        v12_backend="postgresql",
        v12_postgres_schema="jobmitra_v12_dev_20261123_integration",
        ats_v2_enabled=True,
        unified_v12_enabled=True,
        v12_postgres_development=True,
        ats_v2_resume_storage_root=root / "resumes",
        candidate_intake_root=root / "inbox",
    )


@pytest.fixture
def restored(tmp_path):
    cfg = restore_settings(tmp_path.resolve())
    cfg.ats_v2_resume_storage_root.mkdir()
    engine = postgres.build_postgres_engine(cfg)
    with engine.connect() as c:
        assert c.scalar(
            text("SELECT current_database()='intake_test' AND inet_server_addr() IS NULL")
        )
    postgres.validate_postgres(engine)
    try:
        yield engine, cfg
    finally:
        engine.dispose()


def decision(detail, action="talent", **kw):
    return review.Decision(
        **{
            **dict(
                action=action,
                actor_name="Demo reviewer",
                revision=detail["revision"],
                category=detail["item"]["category"],
                source=detail["item"]["source"],
                confirmed=True,
            ),
            **kw,
        }
    )


def test_pg_workflow(restored):
    engine, cfg = restored
    suffix = uuid4().hex[:9]
    email = suffix + "@example.test"
    root = cfg.candidate_intake_root
    box = fixture(
        root,
        [
            message(gmail_id="one", sender=email, files=[docx("Alex Example", email)]),
            message(
                gmail_id="two",
                sender=email,
                subject="Updated resume",
                files=[docx("Alex Example", email) + b" "],
            ),
            message(
                gmail_id="other", sender=suffix + "@other.test", subject="Offer", body="unsubscribe"
            ),
        ],
    )
    box.key = suffix
    assert queue.ingest(engine, box, cfg.resume_max_bytes)["processed"] == 3
    assert queue.ingest(engine, box, cfg.resume_max_bytes)["processed"] == 0
    with engine.connect() as c:
        page = queue.browse(c, box, {"page": 1})
        assert page["total"] == 3
        a, b, other = [i["id"] for i in page["items"]]

    def load(aid):
        with engine.connect() as c:
            return review.details(c, box, aid)

    def save(aid, d, key=None):
        return review.decide(engine, box, cfg, aid, d, "LOCAL_DEVELOPMENT", key or uuid4())

    first = load(a)
    assert first["comparison"]["status"] == "POSSIBLE_DUPLICATE"
    hold = decision(first, "hold", changes={"current_city": "Surat"})
    save(a, hold)
    with pytest.raises(AtsError):
        save(a, hold)
    first = load(a)
    assert first["item"]["fields"]["current_city"] == "Surat"
    job = first["jobs"][0]["id"]
    add = decision(
        first, "add", job_id=job, attachment_id=1, resolution="Other pending application reviewed"
    )
    key = uuid4()
    result = save(a, add, key)
    assert result == save(a, add, key)
    cid = result["candidate_id"]
    assert cid and result["resume_id"]
    second = load(b)
    with engine.connect() as c:
        matches = queue.browse(c, box, {"page": 1, "duplicate": "EXISTING_CANDIDATE"})
        assert matches["total"] == 1 and matches["items"][0]["id"] == b
        queue.browse(c, box, {"page": 1, "jd": "Analyst"})
    candidate = second["comparison"]["matches"][0]
    assert candidate["memberships"][0]["stage_code"] == "POOL"
    args = dict(candidate_id=cid, profile_revision=candidate["revision"])
    with pytest.raises(AtsError, match="Already Added"):
        save(b, decision(second, "add", job_id=job, **args))
    job2 = second["jobs"][1]["id"]
    combined = decision(
        second,
        "reject",
        job_id=job2,
        changes={"current_city": "Indore"},
        approved=["current_city"],
        confirm_updates=True,
        attachment_id=2,
        **args,
    )
    saved = save(b, combined)
    assert saved["candidate_id"] == cid and saved["resume_id"] != result["resume_id"]
    completed = load(b)
    assert completed["comparison"]["matches"][0]["profile"]["current_city"] == "Indore"
    with pytest.raises(AtsError, match="complete"):
        save(b, decision(completed, "resume", attachment_id=2, **args))
    assert save(other, decision(load(other), "non_candidate"))["candidate_id"] is None
    # Reopen the mailbox and scan an overlapping import without resetting decisions.
    reopened = Inbox(root)
    reopened.key = suffix
    assert queue.ingest(engine, reopened, cfg.resume_max_bytes)["processed"] == 0
    with engine.connect() as c:
        done = queue.browse(c, reopened, {"page": 1, "tab": "processed"})
        assert {r["id"]: r["status"] for r in done["items"]} == {
            a: "ADDED_TO_JD",
            b: "REJECTED_FOR_JD",
            other: "NOT_A_CANDIDATE",
        }
        assert done["summary"]["pending"] == 0
        assert (
            c.scalar(text("SELECT count(*) FROM jd_candidates WHERE candidate_id=:c"), {"c": cid})
            == 1
        )
        assert (
            c.scalar(
                text("SELECT count(*) FROM candidate_resumes WHERE candidate_id=:c"), {"c": cid}
            )
            == 2
        )


def batch(restored, messages):
    engine, cfg = restored
    box = fixture(cfg.candidate_intake_root, messages)
    box.key = uuid4().hex
    queue.ingest(engine, box, cfg.resume_max_bytes)
    with engine.connect() as conn:
        rows = queue.browse(conn, box, {"page": 1})["items"]

    def load(i):
        with engine.connect() as conn:
            return review.details(conn, box, rows[i]["id"])

    def save(i, data, key=None):
        return review.decide(
            engine, box, cfg, rows[i]["id"], data, "LOCAL_DEVELOPMENT", key or uuid4()
        )

    return load, save


def test_pg_simultaneous_save_and_next(restored):
    from threading import Barrier

    email = uuid4().hex + "@example.test"
    load, save = batch(restored, [message(sender=email)])
    detail = load(0)
    start = Barrier(2)

    def submit(actor):
        request = decision(detail, "next", actor_name=actor)
        start.wait(timeout=5)
        try:
            return save(0, request)["status"]
        except AtsError as error:
            return error.status

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(submit, ["First reviewer", "Second reviewer"]))
    assert set(results) == {"SAVED_TO_DATABASE", 409}
    assert len(load(0)["history"]) == 1
    with restored[0].connect() as c:
        assert (
            c.scalar(
                text("SELECT count(*) FROM candidates WHERE email_normalized=:email"),
                {"email": email},
            )
            == 1
        )


def test_pg_identity_and_multiple_jobs(restored):
    phone = str(9000000000 + uuid4().int % 1000000000)
    a, b = (uuid4().hex + "@example.test" for _ in range(2))
    load, save = batch(
        restored,
        [
            message(sender=a),
            message(gmail_id="b", sender=b),
            message(gmail_id="c", sender=a),
            message(gmail_id="d", sender=a),
        ],
    )
    note = "Separate application verified"
    first = load(0)
    j1, j2 = first["jobs"][:2]
    cid = save(0, decision(first, "add", job_id=j1["id"], resolution=note))["candidate_id"]
    other = save(1, decision(load(1), changes={"phone": phone}))["candidate_id"]
    save(2, decision(load(2), "draft", changes={"phone": phone}))
    split = load(2)
    assert split["comparison"]["status"] == "CONFLICTING_IDENTITY"
    matches = {m["id"]: m for m in split["comparison"]["matches"]}
    assert "phone" in matches[other]["reasons"] and "email" in matches[cid]["reasons"]
    args = dict(candidate_id=cid, profile_revision=matches[cid]["revision"])
    for remarks in ("", "     ", "  four  "):
        with pytest.raises(AtsError, match="5 characters") as error:
            save(2, decision(split, "talent", identity_choice="link", resolution=remarks, **args))
        assert error.value.code == "INTAKE_IDENTITY_REQUIRED"
    with pytest.raises(AtsError, match="Link or resolve"):
        save(2, decision(split, identity_choice="new", resolution="valid"))
    key = uuid4()
    saved = save(
        2, decision(split, "talent", identity_choice="link", resolution="  email  ", **args), key
    )
    assert saved["candidate_id"] == cid and saved["status"] == "SAVED_TO_DATABASE"
    with restored[0].connect() as c:
        audit = c.scalar(
            text("SELECT details FROM intake_decisions WHERE request_key=:key"), {"key": key}
        )
        assert audit["resolution"] == "email" and audit["identity_choice"] == "link"
    again = load(3)
    assert again["comparison"]["matches"][0]["memberships"][0]["job_id"] == j1["id"]
    result = save(
        3,
        decision(
            again,
            "add",
            job_id=j2["id"],
            identity_choice="link",
            changes={"phone": phone, "current_city": "Pune"},
            approved=["current_city"],
            confirm_updates=True,
            resolution="email",
            **args,
        ),
    )
    assert result["status"] == "ADDED_TO_JD" and result["candidate_id"] == cid
    profile = next(m["profile"] for m in load(3)["comparison"]["matches"] if m["id"] == cid)
    assert profile["current_city"] == "Pune" and profile["phone"] != phone
    with restored[0].connect() as c:
        assert (
            c.scalar(
                text(
                    "SELECT count(*) FROM jd_candidates WHERE candidate_id=:c AND stage_code='POOL'"
                ),
                {"c": cid},
            )
            == 2
        )


def test_pg_failed_publish_transaction_recovery(restored, monkeypatch):
    engine, cfg = restored
    email = uuid4().hex + "@example.test"
    load, save = batch(restored, [message(sender=email, files=[docx("Alex Example", email)])])
    detail = load(0)
    key = uuid4()
    request = decision(detail, "add", job_id=detail["jobs"][0]["id"], attachment_id=1)

    def fail(*args):
        raise RuntimeError("simulated failure after publication")

    with monkeypatch.context() as scoped:
        scoped.setattr(review.jobs, "associate", fail)
        with pytest.raises(RuntimeError, match="simulated failure"):
            save(0, request, key)
    assert not any(p.is_file() for p in cfg.ats_v2_resume_storage_root.rglob("*"))
    assert load(0)["revision"] == 1
    with engine.connect() as c:
        assert not c.scalar(
            text("SELECT count(*) FROM candidates WHERE email_normalized=:e"), {"e": email}
        )
    assert save(0, request, key)["status"] == "ADDED_TO_JD"


def test_pg_closed_while_reviewing(restored):
    from datetime import date, timedelta

    from jobmitra.modules.ats_v2 import attachment_corrections, jobs, workspace_store
    from jobmitra.modules.ats_v2.common import one
    from jobmitra.modules.ats_v2.companies import CompanyGateway
    from jobmitra.modules.ats_v2.schemas import JobCreate

    engine, _ = restored
    with engine.connect() as c:
        company = c.scalar(text("SELECT id FROM companies WHERE is_active=1 LIMIT 1"))
    job = jobs.create_job(
        engine,
        JobCreate(
            title="Intake fixture",
            company_id=company,
            target_date=date.today() + timedelta(days=14),
        ),
        CompanyGateway(engine),
    )
    jid = job["id"]
    load, save = batch(restored, [message(sender=uuid4().hex + "@example.test")])
    detail = load(0)
    assert jid in [j["id"] for j in detail["jobs"]]
    with engine.connect() as c:
        rev = workspace_store.revision(one(c, "job_descriptions", jid))
    attachment_corrections.close_job(
        engine,
        jid,
        attachment_corrections.CloseJD(
            idempotency_key=uuid4(), expected_revision=rev, reason="Isolated test", confirmed=True
        ),
        "LOCAL_DEVELOPMENT",
    )
    with pytest.raises(AtsError, match="no longer active"):
        save(0, decision(detail, "add", job_id=jid))
    assert jid not in [j["id"] for j in load(0)["jobs"]]
    assert not load(0)["history"]


def test_pg_independent_retry(restored, monkeypatch):
    engine, cfg = restored
    box = fixture(cfg.candidate_intake_root, [message(sender=uuid4().hex + "@example.test")])
    box.key = uuid4().hex
    with monkeypatch.context() as scoped:
        scoped.setattr(box, "message", lambda mid: {})
        assert queue.ingest(engine, box, cfg.resume_max_bytes)["failed"] == 1
    with engine.connect() as c:
        row = queue.browse(c, box, {"page": 1})["items"][0]
    assert row["status"] == "PROCESSING_FAILED"
    assert (
        queue.ingest(engine, box, cfg.resume_max_bytes, row["id"], row["revision"])["failed"] == 0
    )
    with engine.connect() as c:
        assert review.details(c, box, row["id"])["status"] == "PENDING_REVIEW"


def test_pg_authorization_filters_and_private_paths(restored, monkeypatch):
    from fastapi.testclient import TestClient
    from pydantic import SecretStr

    _, cfg = restored
    for name in ("db_host", "db_name", "db_user", "db_password"):
        monkeypatch.setenv(
            "JOBMITRA_" + name.upper(),
            str(getattr(cfg, name)) if name != "db_password" else "unused",
        )
    from jobmitra.main import create_app

    token = uuid4().hex
    cfg.unified_v12_operator_token = SecretStr(token)
    inbox = cfg.candidate_intake_root
    mailbox = uuid4().hex + "@example.test"
    fixture(
        inbox,
        [
            message(
                sender=mailbox,
                body="<script>unsafe()</script>",
                files=[docx("Alex Example", mailbox)],
            )
        ],
    )
    (inbox / "mailbox.json").write_text(json.dumps({"mailbox": mailbox}))
    with sqlite3.connect(inbox / "inbox.sqlite3") as db:
        db.execute("UPDATE gmail_messages SET mailbox=?", (mailbox,))
    api = "/api/v12/intake"
    with TestClient(create_app(cfg), base_url="https://testserver") as client:
        client.headers.update({"X-Jobmitra-UI": "1"})
        assert client.get("/workspace-v12/gmail-inbox").status_code == 403
        client.cookies.set("jm_inbound_session", "obsolete")
        for path in ("", "/sync", "/history", "/1", "/1/preview/1", "/1/download/1"):
            assert client.get(api + path).status_code == 403
        for path in ("/sync", "/index", "/process", "/1/check", "/1/decision"):
            assert client.post(api + path, json={}).status_code == 403
        assert client.post("/api/v12/access", json={"token": token}).status_code == 200
        html = client.get("/workspace-v12/gmail-inbox")
        assert html.status_code == 200 and html.headers["cache-control"] == "no-store"
        assert "Private Gmail Inbox" not in html.text and "password" not in html.text
        assert "Lock inbox" not in html.text and "Sync Now" in html.text
        assert client.get(api).status_code == 200
        for path in ("/unlock", "/lock"):
            assert client.post(api + path, json={}).status_code in {404, 405}
        assert client.post(api + "/index").status_code == 200
        assert client.get(api).json()["summary"]["waiting"] == 1
        assert (
            client.post(api + "/process", headers={"Origin": "https://wrong.test"}).status_code
            == 403
        )
        assert client.post(api + "/process").json()["processed"] == 1
        page = client.get(
            api,
            params={
                "min_years": "2",
                "role": "Account",
                "location": "Pune",
                "resume": "yes",
                "from_date": "2026-12-17",
                "to_date": "2026-12-17",
            },
        )
        assert page.json()["total"] == 1
        assert "unsafe()" not in page.text
        aid = page.json()["items"][0]["id"]
        detail = client.get(f"{api}/{aid}")
        assert detail.headers["cache-control"] == "no-store"
        assert "unsafe()" in detail.json()["message"]["body"]
        assert "body_path" not in detail.text and str(inbox) not in detail.text
        assert token not in detail.text
        assert client.get(f"{api}/{aid}/preview/1").json()["status"] == "RESUME"
        assert client.get(f"{api}/{aid}/download/1").status_code == 200
        assert (
            client.post(
                f"{api}/{aid}/decision", json=decision(detail.json()).model_dump()
            ).status_code
            == 422
        )

        response = client.post(
            f"{api}/{aid}/decision",
            json=decision(detail.json(), "draft", actor_name="Spoofed").model_dump(),
            headers={"Idempotency-Key": str(uuid4())},
        )
        assert response.status_code == 200
        shared = client.get(f"{api}/{aid}").json()
        assert shared["history"][0]["actor"] == "Shared ATS operator"
        assert client.get(api).json()["summary"]["applications"] == 1
        assert client.delete("/api/v12/access").status_code == 200
        assert client.get(api).status_code == 403
        assert client.get(f"{api}/{aid}/download/1").status_code == 403


def test_pg_office_inbox_uses_direct_ats_access(restored):
    from fastapi.testclient import TestClient

    from jobmitra.core.office_lan import OFFICE_ACTOR
    from jobmitra.main import create_app

    _, cfg = restored
    cfg.office_lan_enabled = True
    cfg.office_lan_cidrs = "192.168.1.0/24"
    box = fixture(cfg.candidate_intake_root, [message(sender=uuid4().hex + "@example.test")])
    mailbox = uuid4().hex + "@example.test"
    (box.root / "mailbox.json").write_text(json.dumps({"mailbox": mailbox}))
    with sqlite3.connect(box.root / "inbox.sqlite3") as db:
        db.execute("UPDATE gmail_messages SET mailbox=?", (mailbox,))
    api = "/api/v12/intake"
    page = "/workspace-v12/gmail-inbox"
    base = "http://192.168.1.51:8000"
    headers = {"Origin": base, "X-Jobmitra-UI": "1"}
    with TestClient(create_app(cfg), base_url=base, client=("192.168.1.25", 50000)) as client:
        client.headers.update(headers)
        assert client.get(page).status_code == 200
        assert client.post(api + "/process").json()["processed"] == 1
        aid = client.get(api).json()["items"][0]["id"]
        detail = client.get(f"{api}/{aid}").json()
        result = client.post(
            f"{api}/{aid}/decision",
            json=decision(detail, "draft", actor_name="Untrusted").model_dump(),
            headers={"Idempotency-Key": str(uuid4())},
        )
        assert result.status_code == 200
        assert client.get(f"{api}/{aid}").json()["history"][0]["actor"] == OFFICE_ACTOR
        assert not client.cookies
        for forged in ({"Host": "evil.example"}, {"X-Forwarded-For": "192.168.1.25"}):
            assert client.get(page, headers=forged).status_code == 403
            assert client.get(api, headers=forged).status_code == 403
        assert (
            client.post(api + "/process", headers={"Origin": "http://evil.example"}).status_code
            == 403
        )
    with TestClient(create_app(cfg), base_url=base, client=("10.0.0.4", 50000)) as outside:
        assert outside.get(page).status_code == 403
        assert outside.get(api, headers=headers).status_code == 403
        assert outside.post(api + "/process", headers=headers).status_code == 403


def test_document_statuses_and_boundary(tmp_path):
    from pypdf import PdfWriter

    for encrypted in (False, True):
        pdf = PdfWriter()
        pdf.add_blank_page(width=612, height=792)
        if encrypted:
            pdf.encrypt(uuid4().hex)
        data = io.BytesIO()
        pdf.write(data)
        status, _ = document.extract(data.getvalue(), "pdf")
        assert status == ("PASSWORD_PROTECTED" if encrypted else "SCANNED_OR_EMPTY")
    box = fixture(tmp_path.resolve(), [message(files=[b"corrupt"])])
    file = box.message("a")["files"][0]
    assert document.parse(box, "a", file, 1000)[0] == "CORRUPT_OR_UNREADABLE"
    assert document.parse(box, "a", dict(file, extension="exe"), 1000)[0] == "UNSUPPORTED"
    with sqlite3.connect(tmp_path / "inbox.sqlite3") as db:
        db.execute("UPDATE gmail_messages SET body_path='../body.txt'")
    with pytest.raises(AtsError):
        box.message("a")


def test_source_corrections_and_context():
    m = message(
        subject="Application for Accountant",
        body="Candidate name: Alex Example\n"
        "Job description\nExpected CTC: 9 LPA\nEmail: office@employer.test",
    )
    item = draft(m)
    assert "expected_salary_inr" not in item["fields"]
    assert item["fields"]["email"] == m["sender"]
    company = draft(m, {m["sender"]})
    assert company["category"] == "COMPANY_COMMUNICATION"
    assert not company["fields"]
    change = decision(
        dict(revision=1, item=company),
        "draft",
        category="DIRECT_APPLICATION",
        changes={"full_name": "Test Name", "alternative_phone": "9900000000"},
    )
    review.correct(company, change)
    assert company["corrections"]["category"] == "DIRECT_APPLICATION"
    assert company["original"]["category"] == "COMPANY_COMMUNICATION"
    assert company["fields"]["alternative_phone"] == "919900000000"


def test_pg_before_migration_readonly_report(restored):
    from jobmitra.modules.ats_v2.intake.verify import inspect

    engine, cfg = restored
    email = uuid4().hex + "@example.test"
    fixture(cfg.candidate_intake_root, [message(sender=email)])
    with engine.connect() as conn:
        before = conn.scalar(text("SELECT count(*) FROM candidate_intake"))
    report = inspect(cfg)
    assert report["read_only"] and report["messages"] == 1 and report["active_jobs"] > 0
    assert report["master_matches"] == {"NEW_CANDIDATE": 1}
    assert email not in json.dumps(report)
    with engine.connect() as conn:
        assert before == conn.scalar(text("SELECT count(*) FROM candidate_intake"))


def test_pg_headers_restart_and_summary(restored, monkeypatch):
    engine, cfg = restored
    box = fixture(
        cfg.candidate_intake_root,
        [
            message(
                gmail_id=str(i),
                sender=uuid4().hex + "@example.test",
                subject="Application for Analyst",
            )
            for i in range(26)
        ],
    )
    box.key = uuid4().hex
    with monkeypatch.context() as patch:
        patch.setattr(box, "message", lambda *a: pytest.fail("read body during indexing"))
        queue.index(engine, box, 0)
        queue.index(engine, box, 0)
    with engine.connect() as conn:
        data = queue.browse(conn, box, {"q": "Analyst", "page": 2})
        assert len(data["items"]) == 1 and data["summary"]["waiting"] == 26
    assert queue.ingest(engine, box, cfg.resume_max_bytes)["processed"] == 10
    with engine.connect() as conn:
        data = queue.browse(conn, box, {"page": 1, "tab": "applications"})
        assert data["total"] == 10 and data["summary"]["waiting"] == 16
        aid = data["items"][0]["id"]
        detail = review.details(conn, box, aid)
    d = decision(detail, "hold", changes={"current_city": "Indore"})
    review.decide(engine, box, cfg, aid, d, "OPERATOR_TOKEN", uuid4())
    engine.dispose()
    queue.index(engine, box, 0)
    for count in [10, 6, 0]:
        assert queue.ingest(engine, box, cfg.resume_max_bytes)["processed"] == count
    with engine.connect() as conn:
        data = queue.browse(conn, box, {"page": 1, "tab": "held"})
        assert data["total"] == 1 and data["summary"]["total"] == 26
        assert data["items"][0]["fields"]["current_city"] == "Indore"


def test_pg_multiple_records_per_message(restored):
    engine, cfg = restored
    box = fixture(
        cfg.candidate_intake_root,
        [
            message(
                body="",
                subject="",
                files=[
                    docx("Example Tester", uuid4().hex + "@example.test"),
                    docx("Other Tester", uuid4().hex + "@example.test"),
                ],
            )
        ],
    )
    box.key = uuid4().hex
    queue.index(engine, box, 0)
    assert queue.ingest(engine, box, cfg.resume_max_bytes)["processed"] == 2
    with engine.connect() as conn:
        summary = queue.browse(conn, box, {"page": 1})["summary"]
        assert summary["total"] == 1 and summary["applications"] == 2


def test_pg_delivery_unavailable(restored):
    from fastapi.testclient import TestClient
    from pydantic import SecretStr

    from jobmitra.main import create_app

    _, cfg = restored
    cfg.unified_v12_operator_token = SecretStr(uuid4().hex)
    fixture(cfg.candidate_intake_root, [])
    with TestClient(create_app(cfg), base_url="https://testserver") as client:
        client.headers.update({"X-Jobmitra-UI": "1"})
        client.post(
            "/api/v12/access", json={"token": cfg.unified_v12_operator_token.get_secret_value()}
        )
        assert client.post("/api/v12/intake/sync", json={"mode": "custom"}).status_code == 503
        assert client.get("/api/v12/intake").status_code == 200
        for area in ["candidates", "email", "jobs", "gmail-inbox"]:
            response = client.get("/workspace-v12/" + area)
            assert response.status_code == 200
            assert "Gmail Inbox" in response.text and "8015" not in response.text
            assert "Candidate Intake" not in response.text


def test_pg_atomic_many_replay_and_registration_dates(restored, monkeypatch):
    from datetime import datetime

    engine, cfg = restored
    email = uuid4().hex + "@example.test"
    load, save = batch(
        restored,
        [message(sender=email, files=[docx("Alex Example", email)], received=1797105600000)],
    )
    first = load(0)
    ids = [j["id"] for j in first["jobs"][:3]]
    assert len(ids) == 3
    changes = dict(applied_role="Accounts Executive", job_title="Bookkeeper")
    request = decision(first, "add", job_ids=ids, attachment_id=1, changes=changes)
    key = uuid4()
    associate = review.jobs.associate

    def fail(conn, jid, cid):
        if jid == ids[-1]:
            raise RuntimeError("third membership")
        return associate(conn, jid, cid)

    with monkeypatch.context() as patch:
        patch.setattr(review.jobs, "associate", fail)
        with pytest.raises(RuntimeError, match="third"):
            save(0, request, key)
    with engine.connect() as c:
        assert not c.scalar(
            text("SELECT id FROM candidates WHERE email_normalized=:e"), {"e": email}
        )
    assert not load(0)["history"]
    assert not any(p.is_file() for p in cfg.ats_v2_resume_storage_root.rglob("*"))
    for invalid in [[*ids, ids[0]], [*ids, 9999999999]]:
        with pytest.raises(AtsError):
            save(0, decision(first, "add", job_ids=invalid))
    result = save(0, request, key)
    assert result == save(0, request, key)
    assert len({j["membership_id"] for j in result["jobs"]}) == 3
    with pytest.raises(AtsError):
        save(0, request)
    box = Inbox(cfg.candidate_intake_root)
    with engine.connect() as c:
        cid = result["candidate_id"]
        box.key = c.scalar(
            text("SELECT mailbox_key FROM candidate_intake WHERE id=:id"), {"id": result["id"]}
        )
        for table, n in [("jd_candidates", 3), ("candidate_resumes", 1)]:
            assert (
                c.scalar(text(f"SELECT count(*) FROM {table} WHERE candidate_id=:c"), {"c": cid})
                == n
            )
        assert (
            c.scalar(
                text("SELECT count(*) FROM candidates WHERE email_normalized=:e"), {"e": email}
            )
            == 1
        )
    queue.index(engine, box, 0)
    assert queue.ingest(engine, box, cfg.resume_max_bytes)["processed"] == 0
    detail = load(0)
    assert detail["item"]["received"] == 1797105599999
    assert datetime.fromisoformat(detail["registered"]).timestamp() * 1000 > 1797105600000
    assert detail["item"]["job_ids"] == ids and len(detail["history"]) == 1
    assert detail["history"][0]["jobs"] == result["jobs"]
    assert all(detail["item"]["fields"][k] == v for k, v in changes.items())


def test_pg_reject_many_and_held_queue(restored):
    emails = [uuid4().hex + "@example.test" for _ in range(2)]
    load, save = batch(
        restored, [message(sender=emails[0]), message(sender=emails[1], gmail_id="b")]
    )
    save(0, decision(load(0), "hold"))
    held = load(0)
    ids = [j["id"] for j in held["jobs"][:2]]
    result = save(0, decision(held, "reject", job_ids=ids))
    assert len(result["jobs"]) == 2 and all(not j["membership_id"] for j in result["jobs"])
    engine, cfg = restored
    box = Inbox(cfg.candidate_intake_root)
    with engine.connect() as c:
        assert not c.scalar(
            text("SELECT id FROM jd_candidates WHERE candidate_id=:c"),
            {"c": result["candidate_id"]},
        )
        box.key = c.scalar(
            text("SELECT mailbox_key FROM candidate_intake WHERE id=:id"), {"id": result["id"]}
        )
        page = queue.browse(
            c, box, dict(page=1, tab="all", advance=f"{held['item']['received']},{held['id']}")
        )
        assert page["summary"]["rejected"] == 1 and page["summary"]["pending"] == 1
        assert page["next_id"] == load(1)["id"]


def test_parse_once_and_portal_timestamp(tmp_path, monkeypatch):
    box = fixture(tmp_path.resolve(), [message(files=[docx("Alex Example", "alex@example.test")])])
    file = box.message("a")["files"][0]
    result = document.parse(box, "a", file, 1000000)
    assert result[0] == "RESUME"
    monkeypatch.setattr(document.subprocess, "run", lambda *a, **k: pytest.fail("reparsed"))
    assert document.parse(box, "a", file, 1000000) == result
    item = draft(
        message(
            sender="alerts@foundit.in",
            subject="Alex applied | Sales | Sales position",
            body="Applied on: 2026-01-01T00:00:00+05:30",
        )
    )
    assert item["portal_application"] == dict(received=1767205800000, source="Foundit")


def test_pg_receipt_recovery_across_storage_failure(restored, monkeypatch):
    from test_inbox_sync import END, Fake, header, msg

    from jobmitra.modules.ats_v2.intake.inbound import sync
    from jobmitra.modules.ats_v2.intake.inbound.config import Settings, atomic

    engine, cfg = restored
    root = cfg.candidate_intake_root
    folder = root.parent / "private" / "gmail_inbox"
    fake = Fake()
    fake.mailbox = uuid4().hex + "@example.test"
    settings = Settings(
        cfg.model_copy(
            update=dict(
                gmail_sender=fake.mailbox,
                gmail_credentials_file=folder / "credentials.json",
                gmail_token_file=folder / "token.json",
            )
        )
    )
    atomic(settings.binding, {"mailbox": fake.mailbox})
    fake.items = {"g": msg("g", END - 100)}
    fake.items["g"]["payload"]["headers"] = [
        header("From", f"Taylor Example <{fake.mailbox}>"),
        header("Subject", "Application for Analyst"),
    ]
    monkeypatch.setattr(sync, "now", lambda: END)
    worker = sync.Sync(settings, lambda _: fake)

    def outage(stop):
        raise OSError("temporary unavailable")

    worker.start(background=False, actor="Test reviewer", reconcile=outage)
    assert worker.status()["last"] == END and worker.error
    box = Inbox(root)

    def ingest(stop):
        queue.ingest(engine, box, cfg.resume_max_bytes)

    worker = sync.Sync(settings, lambda _: fake)
    worker.start(background=False, reconcile=ingest)
    assert not worker.error
    with engine.connect() as conn:
        rows = queue.browse(conn, box, dict(page=1))["items"]
        assert len(rows) == 1
        saved = review.details(conn, box, rows[0]["id"])
    assert saved["item"]["imported"] == END
    assert saved["item"]["received"] == END - 100
    assert saved["item"]["thread_id"] == "one"
    decision_result = review.decide(
        engine, box, cfg, saved["id"], decision(saved), "LOCAL_DEVELOPMENT", uuid4()
    )
    worker.start(
        "custom",
        background=False,
        from_date="2027-01-14",
        to_date="2027-01-15",
        to_time="13:30",
        reconcile=ingest,
    )
    assert not worker.error and worker.status()["run"]["duplicates"] == 1
    with engine.connect() as conn:
        again = review.details(conn, box, saved["id"])
    assert again["candidate_id"] == decision_result["candidate_id"] and len(again["history"]) == 1


def test_pg_paged_advance_and_summary_only(restored, monkeypatch):
    engine, cfg = restored
    box = fixture(
        cfg.candidate_intake_root,
        [message(gmail_id=str(i), sender=uuid4().hex + "@example.test") for i in range(26)],
    )
    box.key = uuid4().hex
    while queue.ingest(engine, box, cfg.resume_max_bytes)["more"]:
        pass
    monkeypatch.setattr(box, "message", lambda *args: pytest.fail("body in list"))
    monkeypatch.setattr(matching, "active", lambda *args: pytest.fail("rank in list"))
    with engine.connect() as conn:
        first = queue.browse(conn, box, dict(page=1, tab="pending"))
        assert len(first["items"]) == 25 and first["summary"]["pending"] == 26
        last = first["items"][-1]
        nextpage = queue.browse(
            conn, box, dict(page=1, tab="pending", advance=f"{last['received']},{last['id']}")
        )
        assert nextpage["page"] == 2 and nextpage["next_id"] == nextpage["items"][0]["id"]
        end = nextpage["items"][0]
        wrap = queue.browse(
            conn, box, dict(page=2, tab="pending", advance=f"{end['received']},{end['id']}")
        )
        assert wrap["page"] == 1 and wrap["next_id"] == first["items"][0]["id"]


def test_pg_grouped_versions_and_reviewed_merge(restored):
    from types import SimpleNamespace

    from jobmitra.modules.ats_v2 import resumes
    from jobmitra.modules.ats_v2.intake.router import version_preview, versions

    engine, cfg = restored
    email = uuid4().hex + "@example.test"
    one = docx("Alex Example", email)
    two = one + b" "
    three = one + b"  "
    load, save = batch(
        restored,
        [
            message(sender=email, files=[one, two]),
            message(sender=email, gmail_id="second", files=[three]),
            message(sender=email, gmail_id="repeat", files=[one]),
        ],
    )
    first = load(0)
    assert first["comparison"]["status"] == "POSSIBLE_DUPLICATE"
    (sibling,) = first["siblings"]
    args = dict(
        identity_choice="new",
        attachment_id=first["item"]["suggested_file"],
        attachments=[dict(choice="same", file_id=sibling["file_id"], revision=sibling["revision"])],
        changes={"qualification": "BA", "skills": "Excel, Tally", "experience_years": "2"},
    )
    key = uuid4()
    with pytest.raises(AtsError, match="each other attachment"):
        save(0, decision(first, identity_choice="new"))
    d = decision(first, **args)
    saved = save(0, d, key)
    assert save(0, d, key) == saved
    cid = saved["candidate_id"]
    assert len(saved["resume_ids"]) == 2 and load(1)["candidate_id"] == cid
    assert load(1)["status"] == "SAVED_TO_DATABASE" and not saved["jobs"]
    with pytest.raises(AtsError):
        save(1, decision(load(1)))
    second = load(2)
    match = next(m for m in second["comparison"]["matches"] if m["id"] == cid)
    link = dict(
        candidate_id=cid,
        identity_choice="link",
        profile_revision=match["revision"],
        attachment_id=second["item"]["suggested_file"],
        confirm_updates=True,
    )
    with pytest.raises(AtsError):
        save(2, decision(second, **link, approved=["full_name"], changes={"full_name": "Changed"}))
    with pytest.raises(AtsError):
        save(2, decision(second, **link, approved=["skills"], changes={"skills": ""}))
    changes = dict(
        skills="excel, Python",
        qualification="ba; MBA",
        experience_years="3",
        current_employer="New Company",
        job_title="Analyst",
        applied_role="Manager",
    )
    chosen = [j["id"] for j in second["jobs"][:3]]
    result = save(
        2,
        decision(
            second,
            "add",
            **link,
            job_ids=chosen,
            changes=changes,
            approved=[k for k in changes if k != "applied_role"],
        ),
    )
    assert len(result["jobs"]) == 3 and result["candidate_id"] == cid
    repeat = load(3)
    match = next(m for m in repeat["comparison"]["matches"] if m["id"] == cid)
    profile = match["profile"]
    assert profile["skills"] == ["Excel", "Tally", "Python"]
    assert profile["qualification"] == "BA, MBA" and profile["experience_years"] == 3
    assert profile["job_title"] == "Analyst" and profile["current_employer"] == "New Company"
    link.update(profile_revision=match["revision"], attachment_id=repeat["item"]["suggested_file"])
    with pytest.raises(AtsError, match="Already Added"):
        save(3, decision(repeat, "add", **link, job_ids=chosen[:1]))
    assert save(3, decision(repeat, **link))["resume_id"] in saved["resume_ids"]
    history = versions(cid, engine)
    assert [v["version"] for v in history] == [3, 2, 1]
    assert sum(v["is_current"] for v in history) == 1
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(settings=cfg)))
    assert "Alex Example" in version_preview(request, engine, cid, history[1]["id"])["text"]
    resumes.set_current(
        engine, cid, history[1]["id"], history[0]["id"], "Reviewer", "LOCAL_DEVELOPMENT"
    )
    assert [v["version"] for v in versions(cid, engine) if v["is_current"]] == [2]
    assert (
        resumes.download_bytes(engine, cid, history[0]["id"], cfg.ats_v2_resume_storage_root)[0]
        == three
    )
    with engine.connect() as conn:
        assert (
            conn.scalar(
                text("select count(*) from candidate_intake where candidate_id=:c"), {"c": cid}
            )
            == 4
        )
        assert (
            conn.scalar(
                text("select count(*) from jd_candidates where candidate_id=:c"), {"c": cid}
            )
            == 3
        )
        assert conn.scalar(
            text("select details->>'resolution' from intake_decisions where request_key=:k"),
            {"k": key},
        )


@pytest.mark.parametrize("choice", ["different", "exclude"])
def test_pg_attachment_separation(restored, choice):
    a, b = [uuid4().hex + "@example.test" for _ in range(2)]
    load, save = batch(
        restored, [message(files=[docx("First Person", a), docx("Second Person", b)])]
    )
    row = load(0)
    (sibling,) = row["siblings"]
    opt = dict(file_id=sibling["file_id"], revision=sibling["revision"], choice="same")
    d = decision(
        row, identity_choice="new", attachment_id=row["item"]["suggested_file"], attachments=[opt]
    )
    with pytest.raises(AtsError, match="Different contact"):
        save(0, d)
    d.attachments[0].choice = choice
    result = save(0, d)
    assert len(result["resume_ids"]) == 1
    assert load(1)["candidate_id"] is None
    assert load(1)["status"] == ("NOT_A_CANDIDATE" if choice == "exclude" else "PENDING_REVIEW")


def test_inbox_system_classification():
    assert (
        draft(message(sender="mailer-daemon@example.test", subject="Delivery failed", body=""))[
            "category"
        ]
        == "SYSTEM_EMAIL"
    )
    assert (
        draft(message(sender="noreply@example.test", subject="Application for developer"))[
            "category"
        ]
        == "DIRECT_APPLICATION"
    )
