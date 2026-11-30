"""Candidate paste previews and explicit registration on disposable test data."""

import hashlib
import itertools
import json
from uuid import uuid4

import pytest
from sqlalchemy import text
from test_v12_candidate_complete import client as client
from test_v12_candidate_complete import complete as complete
from test_v12_candidate_complete import store as store
from test_v12_candidate_complete import v2 as v2


def preview(c, raw, format_name="AUTO"):
    response = c.post(
        "/api/v12/approved/foundit/preview",
        headers={"Idempotency-Key": str(uuid4())},
        json={"raw": raw, "paste_format": format_name},
    )
    assert response.status_code == 200, response.text
    return response.json()


def counts(engine):
    with engine.connect() as conn:
        return [
            conn.scalar(text("SELECT count(*) FROM " + name))
            for name in ("candidates", "recruitment_events", "candidate_profile_versions")
        ]


@pytest.mark.parametrize(
    "lines", list(itertools.permutations(("Asha Sharma", "+91 98765-00044", "asha@example.test")))
)
def test_resume_header_any_order_is_readonly(complete, store, lines):
    before = counts(store[0])
    raw = "  \n" + "\r\n".join(lines) + "\n  "
    result = preview(complete, raw)
    assert result["candidate"]["full_name"] == "Asha Sharma"
    assert result["candidate"]["email"] == "asha@example.test"
    assert result["candidate"]["phone"] == "+91 98765-00044"
    assert result["source_digest"] == hashlib.sha256(raw.encode()).hexdigest()
    assert counts(store[0]) == before


def test_labelled_inline_header_missing_and_ambiguous_contacts(complete):
    raw = (
        "Email: first@example.test\nMobile: 9876500044\n"
        "Name: Asha Sharma Mobile: 9876500044\nsecond@example.test\n9876500055"
    )
    result = preview(complete, raw)
    assert result["candidate"]["full_name"] == "Asha Sharma"
    assert "phone" not in result["candidate"] and "email" not in result["candidate"]
    assert len(result["contact_options"]["phone"]) == len(result["contact_options"]["email"]) == 2
    missing = preview(complete, "Name: N/A\nMobile: 987654321\nCurrent CTC: 9876543210")
    assert all(key not in missing["candidate"] for key in ("full_name", "phone", "email"))


def test_equivalent_contacts_deduplicate_and_country_codes_are_preserved(complete):
    result = preview(
        complete, "Asha Sharma\n9876500044\n+91 98765-00044\nASHA@example.test\nasha@example.test"
    )
    assert result["contact_options"] == {}
    assert result["candidate"]["email"] == "asha@example.test"
    international = preview(complete, "Full Name: Priya Sharma\nPhone: +44 7700 900123")
    assert international["candidate"]["phone"] == "+44 7700 900123"


@pytest.mark.parametrize("format_name", ["FOUNDIT", "NAUKRI"])
def test_existing_professional_fields_remain_available(complete, format_name):
    raw = f"""{format_name}
Name: Priya Sharma
Phone: 9876500066
Email: priya@example.test
Resume Headline: API Engineer
Current Company: Synthetic Works
Total Experience: 3 years
Annual Salary: 4.50 Lac
Current Location: Pune
Key Skills: Python, PostgreSQL
Preferred Locations: Pune, Indore
Qualification: B.Tech
Registration Purpose: Job search
"""
    result = preview(complete, raw, format_name)
    person = result["candidate"]
    assert person["full_name"] == "Priya Sharma"
    assert person["job_title"] == "API Engineer" and person["current_employer"] == "Synthetic Works"
    assert float(person["current_salary_inr"]) == 450000
    assert person["current_salary_period"] == "ANNUAL"
    assert person["skills"] == ["Python", "PostgreSQL"] and person["experience_years"] == 3
    assert result["extra"]["registration_purpose"] == "Job search"
    assert person["source"] == ("FOUNDIT_PASTE" if format_name == "FOUNDIT" else "OTHER")


def test_save_preserves_exact_original_after_review_and_blocks_duplicates(complete, store):
    raw = "  Naukri\r\nName: Priya Sharma\r\nPhone: +91 9876500066\r\nEmail: priya@example.test\n  "
    parsed = preview(complete, raw)
    key = str(uuid4())
    payload = {
        "candidate": {**parsed["candidate"], "full_name": "Priya Reviewed Sharma"},
        "extra": parsed["extra"],
        "raw_text": raw,
        "paste_format": parsed["paste_format"],
        "source_digest": parsed["source_digest"],
        "confirmed": True,
        "actor_name": "Synthetic reviewer",
        "idempotency_key": key,
    }
    url = "/api/v12/approved/foundit/candidates"
    created = complete.post(url, json=payload, headers={"Idempotency-Key": key})
    assert created.status_code == 201, created.text
    cid = created.json()["candidate"]["id"]
    assert (
        complete.post(url, json=payload, headers={"Idempotency-Key": key}).json()["candidate"]["id"]
        == cid
    )
    with store[0].connect() as conn:
        provenance = json.loads(
            conn.scalar(
                text(
                    "SELECT provenance_json FROM candidate_profile_versions WHERE candidate_id=:id"
                ),
                {"id": cid},
            )
        )
        assert provenance["raw_text"] == raw and provenance["paste_format"] == "NAUKRI"
        event = json.loads(
            conn.scalar(
                text(
                    "SELECT payload_json FROM recruitment_events WHERE candidate_id=:id "
                    "AND event_type='CANDIDATE_PROFILE_REVIEWED'"
                ),
                {"id": cid},
            )
        )
        assert "raw_text" not in event["provenance"]
        assert event["provenance"]["source_digest"] == parsed["source_digest"]
    other = str(uuid4())
    duplicate = complete.post(
        url, json={**payload, "idempotency_key": other}, headers={"Idempotency-Key": other}
    )
    assert duplicate.status_code == 409 and duplicate.json()["code"] == "DUPLICATE_PHONE"
    assert created.json()["candidate"]["full_name"] == "Priya Reviewed Sharma"
    assert counts(store[0])[0] == 2  # Fixture master plus one explicitly saved record.


def test_stale_source_is_rejected_without_writes(complete, store):
    raw = "Name: Asha Sharma\nEmail: asha@example.test"
    parsed = preview(complete, raw)
    before = counts(store[0])
    key = str(uuid4())
    response = complete.post(
        "/api/v12/approved/foundit/candidates",
        headers={"Idempotency-Key": key},
        json={
            "candidate": parsed["candidate"],
            "extra": parsed["extra"],
            "raw_text": raw + " changed",
            "paste_format": parsed["paste_format"],
            "source_digest": parsed["source_digest"],
            "confirmed": True,
            "actor_name": "Synthetic reviewer",
            "idempotency_key": key,
        },
    )
    assert response.status_code == 422 and counts(store[0]) == before


def test_previous_intake_request_fingerprint_remains_compatible():
    from jobmitra.modules.ats_v2.candidate_profiles import Intake, _digest

    data = Intake(
        idempotency_key=uuid4(),
        actor_name="Synthetic reviewer",
        candidate={
            "full_name": "Asha Sharma",
            "email": "asha@example.test",
            "source": "FOUNDIT_PASTE",
        },
        source_digest="a" * 64,
        confirmed=True,
    )
    old_payload = data.model_dump(mode="json", exclude={"paste_format", "raw_text"})
    expected = hashlib.sha256(
        json.dumps(["foundit-register", old_payload], sort_keys=True).encode()
    ).hexdigest()
    assert _digest(data, "foundit-register") == expected
