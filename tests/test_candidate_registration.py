"""Compact registration contracts on disposable SQLite data only."""

import json
from uuid import uuid4

import pytest
from sqlalchemy import text
from test_v12_candidate_complete import client as client
from test_v12_candidate_complete import complete as complete
from test_v12_candidate_complete import store as store
from test_v12_candidate_complete import v2 as v2


def post(client, candidate, **extra):
    return client.post(
        "/api/v12/approved/registration",
        json={"candidate": candidate, **extra},
        headers={"Idempotency-Key": str(uuid4())},
    )


def test_contact_matcher_is_normalized_readonly_and_never_matches_names(complete, store):
    complete.headers["Idempotency-Key"] = str(uuid4())
    engine, _, _, cid, _ = store
    before = complete.get(f"/api/v12/approved/candidates/{cid}/profile").json()
    created = post(
        complete,
        {"full_name": "Contact Check", "phone": "9876543210", "email": "check@example.test"},
    )
    assert created.status_code == 201
    match_id = created.json()["id"]
    with engine.connect() as c:
        counts = [
            c.scalar(text("SELECT count(*) FROM " + t))
            for t in ("candidates", "recruitment_events")
        ]
    for body, field in [
        ({"phone": "+91 98765-43210"}, "phone"),
        ({"email": "CHECK@example.test"}, "email"),
    ]:
        response = complete.post("/api/v12/approved/candidates/identity-matches", json=body)
        assert response.status_code == 200, response.text
        assert response.json()["matches"][0]["id"] == match_id
        assert field in response.json()["matches"][0]["matched_fields"]
        assert not any(k.endswith("_normalized") for k in response.json()["matches"][0])
    assert complete.post(
        "/api/v12/approved/candidates/identity-matches", json={"full_name": "Contact Check"}
    ).json() == {"matches": []}
    assert (
        complete.post(
            "/api/v12/approved/candidates/identity-matches", json={"phone": "bad"}
        ).status_code
        == 422
    )
    assert (
        complete.post(
            "/api/v12/approved/candidates/identity-matches", json={"email": "invalid"}
        ).status_code
        == 422
    )
    assert (
        complete.post(
            "/api/v12/approved/candidates/identity-matches",
            json={"phone": "9876543210"},
            headers={"Origin": "https://other.invalid"},
        ).status_code
        == 403
    )
    with engine.connect() as c:
        assert counts == [
            c.scalar(text("SELECT count(*) FROM " + t))
            for t in ("candidates", "recruitment_events")
        ]
    assert complete.get(f"/api/v12/approved/candidates/{cid}/profile").json() == before
    # A stale/no-match preview never bypasses authoritative validation on save.
    duplicate = post(complete, {"full_name": "Different Name", "phone": "+91 98765 43210"})
    assert duplicate.status_code == 409
    same_name = post(complete, {"full_name": "Contact Check", "email": "different@example.test"})
    assert same_name.status_code == 201


@pytest.mark.parametrize("months", [0, 1, 25, 30, 1199, 1200])
def test_years_canonical_months_skills_salary_periods_resume_and_replay(complete, store, months):
    candidate = {
        "full_name": f"Month Check {months}",
        "experience_years": months / 12,
        "skills": ["Python", "python", "SQL"],
        "current_salary_inr": 25000,
        "current_salary_period": "MONTHLY",
        "expected_salary_inr": 600000,
        "expected_salary_period": "ANNUAL",
    }
    body = {
        "candidate": candidate,
        "experience_months": months,
        "registration_purpose": "Synthetic purpose",
    }
    key = str(uuid4())
    first = complete.post(
        "/api/v12/approved/registration", json=body, headers={"Idempotency-Key": key}
    )
    assert first.status_code == 201, first.text
    replay = complete.post(
        "/api/v12/approved/registration", json=body, headers={"Idempotency-Key": key}
    )
    assert replay.json()["id"] == first.json()["id"] and replay.json()["replayed"]
    profile = complete.get(f"/api/v12/approved/candidates/{first.json()['id']}/profile").json()
    assert profile["candidate"]["experience_years"] == months / 12
    assert profile["extra"]["experience_months"] == months
    assert profile["extra"]["registration_purpose"] == "Synthetic purpose"
    assert profile["candidate"]["skills"] == ["Python", "SQL"]
    assert profile["candidate"]["current_salary_period"] == "MONTHLY"
    assert profile["candidate"]["expected_salary_period"] == "ANNUAL"
    with store[0].connect() as c:
        event = json.loads(
            c.scalar(
                text(
                    "SELECT payload_json FROM recruitment_events WHERE candidate_id=:c "
                    "AND event_type='REGISTRATION_DETAILS'"
                ),
                {"c": first.json()["id"]},
            )
        )
        assert event["experience_months"] == months
        assert not c.exec_driver_sql("PRAGMA foreign_key_check").all()


def test_experience_mismatch_is_rejected_without_writes(complete, store):
    with store[0].connect() as c:
        before = c.scalar(text("SELECT count(*) FROM candidates"))
    response = post(
        complete, {"full_name": "Mismatch", "experience_years": 2.5}, experience_months=31
    )
    assert response.status_code == 422
    with store[0].connect() as c:
        assert c.scalar(text("SELECT count(*) FROM candidates")) == before
