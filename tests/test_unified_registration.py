"""The shared registration workspace uses canonical registration/attachment services."""

from uuid import uuid4

from sqlalchemy import text
from test_unified_v12 import requirement
from test_v12_candidate_complete import client as client
from test_v12_candidate_complete import complete as complete
from test_v12_candidate_complete import store as store
from test_v12_candidate_complete import v2 as v2


def post(c, path, body, key=None):
    return c.post(path, json=body, headers={"Idempotency-Key": key or str(uuid4())})


def test_manual_optional_enrichment_months_and_search_are_atomic(complete, store):
    body = {
        "candidate": {
            "full_name": "Unified Manual",
            "phone": "9876500221",
            "experience_years": 2.5,
            "skills": ["UnifiedSkill"],
            "current_salary_inr": 25000,
            "current_salary_period": "MONTHLY",
        },
        "experience_months": 30,
        "professional_extras": {
            "experience_months": 30,
            "registration_purpose": "Synthetic purpose",
            "hometown": "Indore",
            "employment_history": [{"employer": "Synthetic Works", "job_title": "Engineer"}],
            "education_history": [
                {"institution": "Synthetic University", "qualification": "B.Tech"}
            ],
            "projects": [{"name": "Synthetic project"}],
        },
    }
    key = str(uuid4())
    saved = post(complete, "/api/v12/approved/registration", body, key)
    assert saved.status_code == 201, saved.text
    cid = saved.json()["id"]
    assert post(complete, "/api/v12/approved/registration", body, key).json()["id"] == cid
    profile = complete.get(f"/api/v12/approved/candidates/{cid}/profile").json()
    for field in body["professional_extras"]:
        if field in ("employment_history", "education_history", "projects"):
            for k, v in body["professional_extras"][field][0].items():
                assert profile["extra"][field][0][k] == v
        else:
            assert profile["extra"][field] == body["professional_extras"][field]
    assert (
        complete.get("/api/v12/approved/search", params={"keywords": "UnifiedSkill"}).json()[
            "total"
        ]
        == 1
    )
    with store[0].connect() as c:
        assert not c.exec_driver_sql("PRAGMA foreign_key_check").all()
        assert c.scalar(text("SELECT count(*) FROM candidates WHERE phone='9876500221'")) == 1


def test_registration_followed_by_attach_is_retry_safe_and_does_not_reset_existing_membership(
    complete, store
):
    engine = store[0]
    jid, lid = requirement(store)
    with engine.connect() as c:
        before = dict(
            c.execute(text("SELECT * FROM jd_candidates WHERE id=:l"), {"l": lid}).mappings().one()
        )
        events = c.execute(
            text("SELECT * FROM recruitment_events WHERE jd_candidate_id=:l"), {"l": lid}
        ).all()
    path = f"/api/v12/approved/jobs/{jid}/attach"
    for _ in range(2):
        response = post(complete, path, {"candidate_id": store[3]})
        assert response.status_code == 201, response.text
    with engine.connect() as c:
        assert (
            dict(
                c.execute(text("SELECT * FROM jd_candidates WHERE id=:l"), {"l": lid})
                .mappings()
                .one()
            )
            == before
        )
        assert (
            c.execute(
                text("SELECT * FROM recruitment_events WHERE jd_candidate_id=:l"), {"l": lid}
            ).all()
            == events
        )
    saved = post(
        complete,
        "/api/v12/approved/registration",
        {"candidate": {"full_name": "Unified JD Candidate", "phone": "9876500222"}},
    )
    cid = saved.json()["id"]
    key = str(uuid4())
    attached = post(complete, path, {"candidate_id": cid}, key)
    assert attached.status_code == 201, attached.text
    assert attached.json()["stage_code"] == "CONTACT"
    assert post(complete, path, {"candidate_id": cid}, key).json()["id"] == attached.json()["id"]
    with engine.connect() as c:
        assert (
            c.scalar(
                text("SELECT count(*) FROM jd_candidates WHERE candidate_id=:c AND job_id=:j"),
                {"c": cid, "j": jid},
            )
            == 1
        )
        history = [
            r[0]
            for r in c.execute(
                text("SELECT event_type FROM recruitment_events WHERE jd_candidate_id=:l"),
                {"l": attached.json()["id"]},
            )
        ]
        assert history.count("ADDED") == 1 and history.count("MOVED") == 1
