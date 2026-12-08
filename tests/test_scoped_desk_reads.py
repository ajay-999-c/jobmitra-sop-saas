"""Read parity on an explicitly restored office PostgreSQL copy, never an office write."""

import copy
import os

import pytest
from sqlalchemy import text

from jobmitra.core.config import Settings
from jobmitra.modules.ats_v2 import approved, candidate_registers, desk_reads
from jobmitra.modules.ats_v2.postgres import build_postgres_engine, validate_postgres


@pytest.fixture(scope="module")
def restored():
    socket = os.environ.get("JOBMITRA_PERFORMANCE_RESTORE_SOCKET", "")
    if not socket:
        pytest.skip("Explicit restored PostgreSQL copy required")
    assert socket.startswith("/private/tmp/jobmitra-v12-restore-")
    config = Settings(
        _env_file=None,
        db_host=socket,
        db_name="jobmitra_performance_restore",
        db_user="restore_owner",
        db_password="unused",
        db_sslmode="disable",
        v12_backend="postgresql",
        v12_postgres_development=True,
        ats_v2_enabled=True,
        unified_v12_enabled=True,
        v12_postgres_schema="jobmitra_v12_dev_20261123_integration",
    )
    engine = build_postgres_engine(config)
    validate_postgres(engine)
    with engine.connect() as conn:
        assert conn.execute(text("SELECT current_database(),inet_server_addr()")).first() == (
            "jobmitra_performance_restore",
            None,
        )
    yield engine
    engine.dispose()


def test_candidate_scopes_preserve_all_candidate_facts_and_canonical_rounds(restored):
    full = approved.state(restored)
    # Include every placed member, an unlinked profile, and members of each JD.
    ids = {c["candidate_id"] for c in full["placements"]}
    ids.update(
        j["pipeline"]["items"][0]["candidate_id"] for j in full["jobs"] if j["pipeline"]["items"]
    )
    ids.add(full["candidates"][0]["id"])
    for cid in ids:
        scoped = approved.state(restored, candidate_id=cid)
        assert scoped["candidates"] == [c for c in full["candidates"] if c["id"] == cid]
        for key in ("resumes", "events", "activities", "placements"):
            assert sorted(
                scoped[key], key=lambda r: str(r.get("id", r.get("jd_candidate_id")))
            ) == sorted(
                [r for r in full[key] if r["candidate_id"] == cid],
                key=lambda r: str(r.get("id", r.get("jd_candidate_id"))),
            )
        for job in scoped["jobs"]:
            original = next(j for j in full["jobs"] if j["id"] == job["id"])
            assert job["workflow"]["rounds"] == original["workflow"]["rounds"]
            assert all(m["candidate_id"] == cid for m in job["pipeline"]["items"])


def test_company_summaries_and_revision_match_canonical_master(restored):
    full = approved.state(restored)
    summary = desk_reads.companies(restored)
    assert sorted(summary["placements"], key=lambda r: r["jd_candidate_id"]) == sorted(
        full["placements"], key=lambda r: r["jd_candidate_id"]
    )
    assert {c["id"] for c in summary["companies"]} == {c["id"] for c in full["companies"]}
    for c in summary["companies"]:
        expected = next(row for row in full["companies"] if row["id"] == c["id"])
        assert c["revision"] == expected["revision"]
        assert "contacts" not in c and "contacts_json" not in c
    cid = summary["companies"][0]["id"]
    detail = desk_reads.company(restored, cid)
    assert detail["revision"] == summary["companies"][0]["revision"]


def test_dashboard_metrics_are_global_not_a_partial_client_page(restored):
    result = candidate_registers.dashboard(restored, candidate_registers.Filters())
    with restored.connect() as conn:
        assert result["total_candidates_all_time"] == conn.scalar(
            text("SELECT count(*) FROM candidates")
        )
    full = approved.state(restored)
    assert result["metrics"]["linked"] == len(
        {m["candidate_id"] for j in full["jobs"] for m in j["pipeline"]["items"]}
    )
    assert len(result["recent"]) <= 5
    assert len(desk_reads.options(restored)["sources"]) > 0
    assert "skills" not in desk_reads.options(restored)
    assert desk_reads.options(restored, include_skills=True)["skills"]


def test_lazy_resume_register_and_compact_history_are_lossless(restored):
    full = approved.state(restored)
    docs = desk_reads.documents(restored)
    assert docs["resumes"] == full["resumes"]
    assert {c["id"] for c in docs["candidates"]} == {r["candidate_id"] for r in docs["resumes"]}
    compact = desk_reads.compact_history(copy.deepcopy(full))
    for before, after in zip(full["events"], compact["events"], strict=True):
        assert after["before"] == before.get("before_json")
        assert after["after"] == before["after_json"]
        assert after["payload"] == before["payload_json"]
        assert "payload_json" not in after
    assert len(compact["events"]) == len(full["events"])
    assert compact["placements"] == full["placements"]


def test_new_records_duplicate_race_and_document_readback_preserve_restored_rows(
    restored, tmp_path
):
    """Mutation coverage uses synthetic records in the restored database itself."""
    import hashlib
    import json
    from collections import Counter
    from concurrent.futures import ThreadPoolExecutor
    from io import BytesIO
    from uuid import uuid4

    from reportlab.pdfgen.canvas import Canvas

    from jobmitra.modules.ats_v2 import candidates, jobs, resumes, unified
    from jobmitra.modules.ats_v2.candidate_schemas import CandidateCreate, CandidatePatch
    from jobmitra.modules.ats_v2.common import AtsError
    from jobmitra.modules.ats_v2.companies import CompanyGateway
    from jobmitra.modules.ats_v2.schemas import JobCreate

    # Fingerprint every installed application base table, including manifests and
    # tables whose primary key is not named id. Values/IDs remain inside hashes.
    with restored.connect() as conn:
        tables = sorted(
            conn.execute(
                text(
                    "SELECT table_name FROM information_schema.tables WHERE "
                    "table_schema=:schema AND table_type='BASE TABLE'"
                ),
                {"schema": restored._v12_schema},
            ).scalars()
        )

    def fingerprints():
        with restored.connect() as conn:
            return {
                table: Counter(
                    hashlib.sha256(
                        json.dumps(dict(row), sort_keys=True, default=str).encode()
                    ).hexdigest()
                    for row in conn.execute(
                        text('SELECT * FROM "' + table.replace('"', '""') + '"')
                    ).mappings()
                )
                for table in tables
            }

    before = fingerprints()
    suffix = uuid4().hex
    company = unified.create_company(
        restored,
        unified.CompanyCreate(
            idempotency_key=uuid4(),
            actor_name="Isolated performance test",
            company_name="Performance Test " + suffix,
        ),
        "LOCAL_DEVELOPMENT",
    )
    data = CandidateCreate(
        full_name="Performance Test " + suffix,
        email="perf-" + suffix + "@example.invalid",
        skills=["PerformanceRegression"],
    )

    def register(_):
        try:
            return candidates.create_candidate(restored, data)["id"]
        except AtsError as error:
            assert error.status == 409
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(register, range(2)))
    assert sum(r is not None for r in results) == 1
    cid = next(r for r in results if r is not None)
    candidates.update_candidate(restored, cid, CandidatePatch(job_title="Reviewed test title"))
    assert (
        approved.state(restored, candidate_id=cid)["candidates"][0]["job_title"]
        == "Reviewed test title"
    )
    job = jobs.create_job(
        restored,
        JobCreate(
            company_id=company["id"],
            title="Performance regression",
            target_date=unified.office_today(),
        ),
        CompanyGateway(restored),
    )
    from types import SimpleNamespace

    from starlette.requests import Request
    from starlette.responses import Response

    from jobmitra.modules.ats_v2 import unified_router
    from jobmitra.modules.ats_v2.approved_router import selected_jd_state

    assert unified_router.router  # Exercise the normal public-router import order.

    scope = {
        "type": "http",
        "headers": [],
        "app": SimpleNamespace(state=SimpleNamespace(settings=SimpleNamespace(jd_poll_seconds=15))),
    }
    first_response = Response()
    selected_jd_state(job["id"], Request(scope), first_response, restored, compact=True)
    link = jobs.associate(restored, job["id"], cid)
    assert link["candidate_id"] == cid
    changed_response = Response()
    selected_jd_state(job["id"], Request(scope), changed_response, restored, compact=True)
    assert changed_response.headers["etag"] != first_response.headers["etag"]
    scope["headers"] = [(b"if-none-match", changed_response.headers["etag"].encode())]
    cached = selected_jd_state(job["id"], Request(scope), Response(), restored, compact=True)
    assert cached.status_code == 304 and cached.body == b""

    with pytest.raises(AtsError):
        jobs.associate(restored, job["id"], cid)
    data = BytesIO()
    pdf = Canvas(data)
    pdf.drawString(40, 700, "Isolated synthetic resume")
    pdf.save()
    document = resumes.upload_resume(
        restored,
        cid,
        tmp_path / "private-resumes",
        data.getvalue(),
        "synthetic.pdf",
        10 * 1024 * 1024,
    )
    downloaded, media, filename = resumes.download_bytes(
        restored, cid, document["id"], tmp_path / "private-resumes"
    )
    assert downloaded == data.getvalue() and filename == "synthetic.pdf"
    assert media == "application/pdf"
    stored = resumes.list_resumes(restored, cid)
    assert any(r["id"] == document["id"] for r in stored)
    assert any(r["id"] == document["id"] for r in desk_reads.documents(restored)["resumes"])
    after = fingerprints()
    for table, records in before.items():
        assert all(after[table][key] >= value for key, value in records.items()), table
