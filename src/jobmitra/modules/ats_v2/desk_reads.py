"""Scoped presentation reads. Never initialize a schema or write business records."""

import json

from sqlalchemy import text

from . import approved, candidate_registers, resumes, unified
from .database import begin_read


def options(engine, include_skills=False):
    with engine.connect() as conn:
        result = {
            "sources": candidate_registers.source_options(conn),
            "today": unified.office_today().isoformat(),
        }
        if include_skills:
            result["skills"] = sorted(
                {
                    skill
                    for row in conn.execute(text("SELECT skills_json FROM candidates"))
                    for skill in json.loads(row[0])
                },
                key=str.casefold,
            )
        return result


def company(engine, company_id):
    """Use the same revision and field normalization as the legacy snapshot."""
    from .common import AtsError

    with engine.connect() as conn:
        row = (
            conn.execute(text("SELECT * FROM companies WHERE id=:id"), {"id": company_id})
            .mappings()
            .first()
        )
        if row is None:
            raise AtsError("Company not found.", 404)
        return {
            **{
                key: row[key]
                for key in (
                    "id",
                    "company_name",
                    "address_line",
                    "city",
                    "state",
                    "postal_code",
                    "is_active",
                    "updated_at",
                )
            },
            "revision": approved.company_revision(row),
            "phones": json.loads(row["general_phone_numbers_json"]),
            "contacts": json.loads(row["contacts_json"]),
            "source_ids": json.loads(row["source_register_ids_json"]),
        }


def companies(engine):
    """Small directory and placement summaries required by the existing charts.

    Contact/address detail and all candidate history are deliberately absent.
    The approved directory filters these small summaries locally; master records
    remain canonical and are fetched separately before viewing/editing them.
    """
    with engine.connect() as conn:
        begin_read(conn)
        rows = [
            {k: r[k] for k in ("id", "company_name", "city", "is_active")}
            | {"revision": approved.company_revision(r)}
            for r in conn.execute(
                text("SELECT * FROM companies ORDER BY company_name_key,id")
            ).mappings()
        ]
        placements = [
            dict(r)
            for r in conn.execute(
                text("SELECT * FROM v_company_placement_register ORDER BY jd_candidate_id DESC")
            ).mappings()
        ]
        requirements = [
            dict(r)
            for r in conn.execute(
                text("SELECT id,company_id,title,status FROM job_descriptions ORDER BY id DESC")
            ).mappings()
        ]
    return {
        "companies": rows,
        "placements": placements,
        "jobs": requirements,
        "today": unified.office_today().isoformat(),
    }


def documents(engine):
    """Resume register metadata only. Documents themselves use private downloads."""
    from .candidates import candidate_dict

    with engine.connect() as conn:
        begin_read(conn)
        people = [
            candidate_dict(r)
            for r in conn.execute(
                text(
                    "SELECT * FROM candidates WHERE id IN (SELECT candidate_id FROM "
                    "candidate_resumes)"
                )
            ).mappings()
        ]
        versions = [
            resumes._resume_public(r)
            for r in conn.execute(
                text("SELECT * FROM candidate_resumes ORDER BY created_at DESC,id DESC")
            ).mappings()
        ]
    return {"candidates": people, "resumes": versions}


def compact_history(state):
    """Remove wire aliases, never facts. Full legacy state remains unchanged."""
    for event in state["events"]:
        event["before"] = event.pop("before_json", None)
        event["after"] = event.pop("after_json", None)
        event["payload"] = event.pop("payload_json", None)
    for activity in state["activities"]:
        activity.pop("details_json", None)
    return state
