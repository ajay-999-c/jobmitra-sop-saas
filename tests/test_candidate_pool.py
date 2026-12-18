"""Disposable PostgreSQL only. No email or external services."""

import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from uuid import uuid4, uuid5

import psycopg
from sqlalchemy import text
from test_unified_v12 import ROLE, action, requirement

from jobmitra.modules.ats_v2 import candidate_pool as pool
from jobmitra.modules.ats_v2 import candidates, jobs, unified
from jobmitra.modules.ats_v2.candidate_schemas import CandidateCreate
from jobmitra.modules.ats_v2.companies import CompanyGateway
from jobmitra.modules.ats_v2.database import transaction
from jobmitra.modules.ats_v2.schemas import JobCreate, MoveInput

pytest_plugins = ["test_v12_creation_failures"]


def opening(store, title="Accounts Executive", company=None):
    engine, owner, *_ = store
    return jobs.create_job(
        engine,
        JobCreate(
            company_id=company or owner,
            title=title,
            skills=["Tally", "Excel"],
            location="Indore",
            target_date=unified.office_today(),
        ),
        CompanyGateway(engine),
    )["id"]


def test_priority_parallel_filters_and_membership(office, pg_store):
    store = pg_store[0]
    db = store[0]
    jid = opening(store)
    url = f"/api/v12/approved/jobs/{jid}/pool"

    def person(name, title, **extra):
        return candidates.create_candidate(
            db, CandidateCreate(full_name=name, job_title=title, **extra)
        )["id"]

    unrelated = person("Unrelated", "Sales Executive", skills=["Excel"], current_city="Indore")
    role = person("Role match", "Accountant", skills=["Tally"], phone="9876501234")
    prior = person("Screened", "Associate")
    for n in range(3):
        company = str(uuid4())
        with transaction(db) as conn:
            conn.execute(
                text(
                    "INSERT INTO companies(id,company_name,company_name_key,contacts_json) "
                    "VALUES (:id,:name,:name,'[]')"
                ),
                dict(id=company, name=f"client {n}"),
            )
        old = opening(store, "Senior Accountant", company)
        link = jobs.attach_contact(db, old, prior)
        jobs.move_candidate(db, old, link["id"], MoveInput(stage_code="SCREENING"))
    r = office.post(
        "/api/v12/approved/registration",
        json={
            "candidate": {
                "full_name": "Direct priority",
                "phone": "9786512345",
                "source": "MANUAL",
            },
            "registration_job_id": jid,
        },
        headers={"Idempotency-Key": str(uuid4())},
    )
    assert r.status_code == 201, r.text
    direct = r.json()["id"]

    def get(**params):
        response = office.get(url, params=params)
        assert response.status_code == 200, response.text
        return response.json()

    result = get()
    assert [p["id"] for p in result["items"]] == [direct, prior, role]
    assert result["items"][1]["active_count"] == 3
    assert result["items"][2]["matched"] == ["Tally"]
    assert not jobs.pipeline(db, jid)["items"]
    assert get(previous=old)["total"] == 1 and get(q="98765 01234")["total"] == 1
    assert get(page=2, page_size=1)["items"][0]["id"] == prior
    assert get(tab="all", q="Unrelated")["items"][0]["id"] == unrelated
    key = str(uuid4())

    def add(ids):
        return office.post(
            url,
            json={"candidate_ids": ids, "actor_name": "Office"},
            headers={"Idempotency-Key": key},
        )

    first = add([direct, prior, prior])
    assert first.status_code == 200, first.text
    assert len(first.json()["added"]) == 2
    assert add([direct, prior]).json() == first.json()
    assert add([role]).status_code == 409
    assert get()["counts"] == dict(recommended=1, linked=2, all=5)
    assert get(tab="linked")["items"][0]["id"] == direct
    assert len(office.get(f"/api/v12/approved/candidates/{prior}/pool-history").json()["jobs"]) == 4
    assert [x["stage_code"] for x in jobs.pipeline(db, jid)["items"]] == ["CONTACT"] * 2
    with ThreadPoolExecutor(2) as workers:
        results = list(
            workers.map(
                lambda _: jobs.attach_selected(db, jid, [role, prior], "Tester", ROLE), range(2)
            )
        )
    assert sum(len(r["added"]) for r in results) == 1
    assert len(jobs.pipeline(db, jid)["items"]) == 3


def test_selection_release_and_atomic_failure(office, pg_store):
    store = pg_store[0]
    db, _, _, cid, _ = store
    old, lid = requirement(store)
    jid = opening(store, "Synthetic Engineer")
    new = candidates.create_candidate(
        db, CandidateCreate(full_name="Extra", job_title="Synthetic Engineer")
    )["id"]
    unified.outcome(db, old, lid, action("SELECT"), ROLE)
    assert (
        pool.page(db, jid, pool.Filters(availability="restricted", tab="all"))["items"][0]["id"]
        == cid
    )
    r = office.post(
        f"/api/v12/approved/jobs/{jid}/pool",
        json={"candidate_ids": [new, cid], "actor_name": "Office"},
        headers={"Idempotency-Key": str(uuid4())},
    )
    assert r.status_code == 409
    assert not jobs.pipeline(db, jid)["items"]
    unified.outcome(db, old, lid, action("NOT_JOINED", reason="Reviewed non-joining"), ROLE)
    assert pool.page(db, jid, pool.Filters())["items"][0]["id"] == cid
    assert len(jobs.attach_selected(db, jid, [new, cid], "Tester", ROLE)["added"]) == 2


def test_origin_survives_later_application(pg_store):
    store, settings = pg_store
    db, _, _, other, _ = store
    jid = opening(store)
    schema = db._v12_schema
    with psycopg.connect(
        host=settings.db_host, dbname="postgres", user="restore_owner", autocommit=True
    ) as raw:
        raw.execute(
            (Path(pool.__file__).with_name("intake") / "intake.sql")
            .read_text()
            .replace("__V12_SCHEMA__", schema)
        )
    cid = candidates.create_candidate(db, CandidateCreate(full_name="Portal", source="EMAIL"))["id"]
    key = uuid4()
    with transaction(db) as conn:
        conn.execute(
            text("""INSERT INTO recruitment_events(candidate_id,event_type,before_json,payload_json)
            VALUES(:id,'CANDIDATE_PROFILE_REVIEWED','{}',:p)"""),
            dict(
                id=cid,
                p=json.dumps(
                    dict(
                        idempotency_key=str(uuid5(key, "profile")),
                        provenance=dict(method="EMAIL_REVIEWED"),
                    )
                ),
            ),
        )
        for i, (person, k, src) in enumerate(
            [(cid, key, "Foundit"), (cid, uuid4(), "Naukri"), (other, uuid4(), "Direct Gmail")]
        ):
            aid = conn.scalar(
                text("""INSERT INTO candidate_intake(mailbox_key,gmail_id,local_id,
                    slot,received,status,candidate_id,duplicate,payload,suggestions)
                VALUES('test',:g,:i,1,0,'SAVED_TO_DATABASE',:c,'','{}','[]') RETURNING id"""),
                dict(g=str(i), i=i, c=person),
            )
            conn.execute(
                text("""INSERT INTO intake_decisions(request_key,fingerprint,
                    application_id,revision,action,actor,actor_role,details)
                VALUES(:k,'test',:aid,1,'talent','Test','Test',CAST(:d AS jsonb))"""),
                dict(
                    k=k,
                    aid=aid,
                    d=json.dumps(
                        dict(
                            channel="Gmail Inbox",
                            result=dict(candidate_id=person),
                            source=src,
                            applied_role="Accountant",
                        )
                    ),
                ),
            )
    page = pool.page(db, jid, pool.Filters(source="Gmail Inbox"))
    assert page["total"] == 1 and page["items"][0]["portal"] == "Foundit"
    assert len(pool.history(db, cid)["applications"]) == 2


def test_confirmed_joining_and_preferences(pg_store):
    store = pg_store[0]
    engine, _, _, cid, _ = store
    old, lid = requirement(store)
    target = opening(store, "Synthetic Engineer")
    unified.outcome(engine, old, lid, action("SELECT"), ROLE)
    unified.outcome(
        engine, old, lid, action("JOIN", confirmation_evidence="Confirmed by test candidate"), ROLE
    )
    unavailable = candidates.create_candidate(
        engine,
        CandidateCreate(
            full_name="Unavailable profile",
            job_title="Synthetic Engineer",
            availability="UNAVAILABLE",
        ),
    )["id"]
    assert pool.page(engine, target, pool.Filters())["total"] == 0
    restricted = pool.page(engine, target, pool.Filters(tab="all", availability="restricted"))
    assert {p["id"] for p in restricted["items"]} == {cid, unavailable}
    assert not any(p["can_allocate"] for p in restricted["items"])
    assert not candidates.get_candidate(engine, unavailable)["can_allocate"]


def test_default_page_and_domain_match(pg_store):
    store = pg_store[0]
    db = store[0]
    jid = opening(store)
    with transaction(db) as conn:
        conn.execute(
            text("""INSERT INTO candidates(full_name,job_title)
        SELECT 'Profile '||n,'Accountant' FROM generate_series(1,21) n""")
        )
        conn.execute(
            text("""UPDATE job_descriptions SET experience_min=2 WHERE id=:id"""), {"id": jid}
        )
    last = candidates.create_candidate(
        db,
        CandidateCreate(
            full_name="Related professional",
            current_city="Indore",
            experience_years=4,
            primary_domain="Accounting",
        ),
    )["id"]
    first = pool.page(db, jid, pool.Filters())
    assert first["total"] == 22 and len(first["items"]) == 20
    second = pool.page(db, jid, pool.Filters(page=2))
    assert second["items"][-1]["id"] == last and second["items"][-1]["priority"] == 4
    assert not {p["id"] for p in first["items"]} & {p["id"] for p in second["items"]}
