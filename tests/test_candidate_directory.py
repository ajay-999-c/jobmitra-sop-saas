"""Unified directory matching/filtering uses only disposable candidate records."""

import pytest
from sqlalchemy import text
from test_v12_candidate_registers import api as api
from test_v12_candidate_registers import enabled as enabled
from test_v12_candidate_registers import prepared as prepared
from test_v12_candidate_registers import seed
from test_v12_candidate_registers import store as store
from test_v12_candidate_registers import v2 as v2


def test_combined_identity_professional_filters_registration_dates_and_source(api):
    client, engine, _ = api
    for i, (stamp, source, active) in enumerate(
        [
            ("2026-11-20T18:29:59.999Z", "EMAIL", 1),
            ("2026-11-20T18:30:00Z", "EMAIL", 1),
            ("2026-11-20T18:29:59Z", "WALK_IN", 1),
            ("2026-11-20T18:29:59Z", "EMAIL", 0),
        ]
    ):
        seed(
            engine,
            f"Directory Engineer {i}",
            stamp,
            source,
            search_text="python postgresql",
            current_city="Pune",
            experience_years=4,
            expected_salary_inr=600000,
            expected_salary_period="ANNUAL",
            expected_salary_basis="CTC",
            notice_days=30,
            availability="AVAILABLE",
            is_active=active,
            email=f"directory-{i}@example.test",
            phone=f"+91 98765-0000{i}",
            phone_normalized=f"91987650000{i}",
        )
    params = dict(
        keywords="Python PostgreSQL",
        match="ALL",
        location="Pune",
        experience_min=3,
        experience_max=5,
        salary_min=50000,
        salary_max=50000,
        salary_period="MONTHLY",
        salary_basis="CTC",
        max_notice_days=30,
        availability="AVAILABLE",
        period="CUSTOM",
        date_from="2026-11-20",
        date_to="2026-11-20",
        source="EMAIL",
        include_unknown_experience=False,
        include_unknown_salary=False,
        include_unknown_notice=False,
        include_inactive=True,
        sort="registered",
    )
    data = client.get("/api/v12/approved/search", params=params).json()
    assert data["total"] == 2 and data["pages"] == 1
    assert [r["full_name"] for r in data["items"]] == [
        "Directory Engineer 0",
        "Directory Engineer 3",
    ]
    for keywords in ["directory-0@example.test", "+91 98765-00000", '"Directory Engineer 0"']:
        result = client.get(
            "/api/v12/approved/search",
            params={**params, "keywords": keywords, "identity_lookup": True},
        ).json()
        assert result["total"] == 1 and result["items"][0]["full_name"] == "Directory Engineer 0"
    assert (
        client.get("/api/v12/approved/search", params={**params, "include_inactive": False}).json()[
            "total"
        ]
        == 1
    )
    assert (
        client.get(
            "/api/v12/approved/search", params={**params, "keywords": "%' OR 1=1 --"}
        ).json()["total"]
        == 0
    )
    # The compatible historical directory endpoint and dashboard remain available.
    assert client.get("/api/v12/approved/candidate-directory").status_code == 200
    assert client.get("/api/v12/approved/candidate-dashboard").status_code == 200


def test_paged_results_default_directory_visibility_and_read_only(api):
    client, engine, _ = api
    ids = [seed(engine, f"Page {i:02}", f"2026-11-{i + 1:02}T01:00:00Z") for i in range(27)]
    with engine.connect() as conn:
        before = conn.execute(text("SELECT * FROM candidates ORDER BY id")).all()
        events = conn.scalar(text("SELECT count(*) FROM recruitment_events"))
    params = dict(sort="registered", page_size=20, include_inactive=True, source="WALK_IN")
    first = client.get("/api/v12/approved/search", params=params).json()
    second = client.get("/api/v12/approved/search", params={**params, "page": 2}).json()
    assert first["total"] == second["total"] == 27
    assert first["pages"] == second["pages"] == 2
    assert len(first["items"]) == 20 and len(second["items"]) == 7
    assert [row["id"] for row in first["items"] + second["items"]] == ids[::-1]
    with engine.connect() as conn:
        assert conn.execute(text("SELECT * FROM candidates ORDER BY id")).all() == before
        assert conn.scalar(text("SELECT count(*) FROM recruitment_events")) == events
        assert not conn.exec_driver_sql("PRAGMA foreign_key_check").all()


@pytest.mark.parametrize(
    "params",
    [
        {"period": "CUSTOM"},
        {"period": "CUSTOM", "date_from": "2026-11-20", "date_to": "2026-11-19"},
        {"source": "FAKE"},
        {"page_size": 101},
        {"page": 0},
    ],
)
def test_filter_validation(api, params):
    assert api[0].get("/api/v12/approved/search", params=params).status_code == 422
