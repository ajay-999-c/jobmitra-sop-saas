"""JD sourcing projections. Recommendations never create recruitment events."""

import heapq
import json
import re
from collections import defaultdict
from functools import lru_cache
from typing import Literal
from uuid import UUID, uuid5

from pydantic import Field
from sqlalchemy import text

from . import candidates, jobs, unified
from .attachment_corrections import removed_sql
from .candidate_registers import LABELS
from .common import one
from .database import begin_read, has_table
from .schemas import Input


class Filters(Input):
    tab: Literal["recommended", "linked", "all"] = "recommended"
    q: str = Field(default="", max_length=500)
    source: str = Field(default="", max_length=120)
    previous: int | None = Field(default=None, ge=1)
    availability: Literal["", "eligible", "available", "confirm", "restricted"] = ""
    page: int = Field(default=1, ge=1, le=1000000)
    page_size: int = Field(default=20, ge=1, le=50)


# Keep occupational nouns. Seniority, job boilerplate and office basics alone
# are not evidence of a similar profession.
GENERIC = frozenset(
    """a an and of in or for the with at to executive manager assistant associate head
senior junior sr jr lead trainee officer general specialist staff team deputy director
job jobs work experience professional required skills good excellent communication
basic knowledge ability computer ms microsoft office excel word english hindi
candidate role management support coordinator operations administration""".split()
)
ALIASES = {
    "js": "javascript",
    "accounts": "accounting",
    "accountant": "accounting",
    "accountants": "accounting",
    "recruiter": "recruitment",
    "recruiting": "recruitment",
    "recruiters": "recruitment",
    "developers": "developer",
    "programmer": "developer",
    "sale": "sales",
    "engineers": "engineer",
    "representative": "executive",
    "logistic": "logistics",
    "telecaller": "telecalling",
}
BROAD = {
    "developer",
    "engineering",
    "engineer",
    "sales",
    "marketing",
    "data",
    "business",
    "software",
    "service",
    "customer",
    "technical",
    "finance",
    "design",
    "designer",
    "analyst",
    "project",
    "field",
    "production",
    "product",
    "it",
    "digital",
    "online",
    "retail",
    "industrial",
    "development",
}


@lru_cache(maxsize=2048)
def terms(value):
    s = re.sub(r"\bhuman resources?\b", "hr", (value or "").casefold())
    s = re.sub(r"\b(talent acquisition|staffing)\b", "recruitment", s)
    s = re.sub(r"\b(bde|bdm)\b", "business development", s)
    s = re.sub(r"\bsoftware engineer\b", "software developer", s)
    words = (ALIASES.get(w, w) for w in re.findall(r"[\w+#]+", s))
    return frozenset(w for w in words if len(w) > 1 and w not in GENERIC and not w.isdecimal())


def related(left, right):
    common = left & right
    return bool(common) and (
        left == right
        or len(common) >= 2
        or bool(common - BROAD)
        and len(common) * 2 >= min(len(left), len(right))
    )


@lru_cache(maxsize=1024)
def skill_names(values):
    return [
        s.strip() for v in json.loads(values or "[]") for s in re.split("[,;|]", v) if s.strip()
    ]


def fit(job, p):
    facts = []
    locations = job["locations"]
    if locations and any(
        s and s.strip().casefold() in locations
        for s in [p["current_city"], *json.loads(p["preferred_cities_json"])]
    ):
        facts.append("Location")
    years = p["experience_years"]
    lo, hi = job["experience_min"], job["experience_max"]
    if (
        years is not None
        and (lo is not None or hi is not None)
        and (lo is None or years >= lo)
        and (hi is None or years <= hi)
    ):
        facts.append("Experience")
    if related(terms(job["qualification"]), terms(p["qualification"])):
        facts.append("Qualification")
    if (
        job["salary_max_inr"]
        and p["expected_salary_inr"]
        and job["salary_period"]
        and p["expected_salary_period"]
        and job["salary_basis"] != "UNKNOWN"
        and job["salary_basis"] == p["expected_salary_basis"]
        and float(p["expected_salary_inr"])
        * (12 if p["expected_salary_period"] == "MONTHLY" else 1)
        <= float(job["salary_max_inr"]) * (12 if job["salary_period"] == "MONTHLY" else 1)
    ):
        facts.append("Salary")
    return facts


def origins(conn, only=None):
    """Creation evidence is immutable. Later applications supplement it, never replace it."""
    facts = defaultdict(dict)
    where = " AND candidate_id=:cid" if only else ""
    for cid, kind, label, job, key, method, fmt, registration in conn.execute(
        text(
            """
        SELECT candidate_id,event_type,json_extract(payload_json,'$.source_label'),
        coalesce(json_extract(payload_json,'$.registration_job_id'),
            json_extract(payload_json,'$.provenance.registration_job_id')),
        json_extract(payload_json,'$.idempotency_key'),
            json_extract(payload_json,'$.provenance.method'),
        json_extract(payload_json,'$.provenance.paste_format'),
        coalesce(json_extract(payload_json,'$.registration_method'),
            json_extract(payload_json,'$.provenance.registration_method'))
        FROM recruitment_events WHERE (event_type='REGISTRATION_DETAILS' OR
        (event_type='CANDIDATE_PROFILE_REVIEWED' AND before_json='{}'))"""
            + where
            + " ORDER BY id"
        ),
        {"cid": only},
    ):
        f = facts[cid]
        if job:
            f["job"] = int(job)
        if method == "EMAIL_REVIEWED":
            f.update(channel="Gmail Inbox", method="Gmail Inbox", creation=key)
        elif kind == "REGISTRATION_DETAILS" or method in (
            "FOUNDIT_REVIEWED",
            "CANDIDATE_PASTE_REVIEWED",
        ):
            f["method"] = registration
            if label in ("Referral", "LinkedIn", "Direct call"):
                f["channel"] = "Employee Referral" if label == "Referral" else label
            if fmt in ("NAUKRI", "FOUNDIT"):
                f["portal"] = fmt.title()
    if (
        conn.dialect.name == "postgresql"
        and has_table(conn, "candidate_intake")
        and has_table(conn, "intake_decisions")
    ):
        sql = """SELECT i.candidate_id,d.request_key,d.details->>'source',
        d.details->>'original_source',
        d.details->>'applied_role',i.payload->'fields'->>'preferred_role',d.details->'jobs',d.action
        FROM candidate_intake i JOIN intake_decisions d ON d.application_id=i.id
        WHERE i.candidate_id IS NOT NULL AND d.details->>'channel'='Gmail Inbox'
        AND d.details->'result'->>'candidate_id'=CAST(i.candidate_id AS text)
        AND d.action NOT IN ('draft','hold','non_candidate')"""
        for cid, key, src, original, applied, preferred, links, action in conn.execute(
            text(sql + (" AND i.candidate_id=:cid" if only else "") + " ORDER BY d.recorded"),
            {"cid": only},
        ):
            f = facts[cid]
            if f.get("creation") == str(uuid5(UUID(str(key)), "profile")):
                f["portal"] = src or original
            f.setdefault("roles", []).extend([applied, preferred])
            for link in links or []:
                if action == "add":
                    f.setdefault("jobs", set()).add(link["job_id"])
                if action == "reject":
                    f.setdefault("rejected", set()).add(link["job_id"])
            if only:
                f.setdefault("applications", []).append(
                    dict(source=src, original=original, role=applied)
                )
    return facts


def links(conn, cid=None):
    sql = (
        """SELECT l.candidate_id,l.job_id,l.stage_code,l.rejected_from_stage,l.selection_outcome,
        j.status,j.title,j.jd_code,c.company_name,r.round_name,l.rejected_round_name,
        """
        + removed_sql("l")
        + """ AS removed
        FROM jd_candidates l JOIN job_descriptions j ON j.id=l.job_id
        JOIN companies c ON c.id=j.company_id LEFT JOIN jd_interview_rounds r ON r.id=l.round_id"""
    )
    for row in conn.execute(
        text(sql + (" WHERE l.candidate_id=:cid" if cid else "") + " ORDER BY l.id DESC"),
        {"cid": cid},
    ).mappings():
        item = dict(row)
        item["active"] = (
            not item["removed"]
            and item["status"] == "ACTIVE"
            and item["stage_code"] not in ("NOT_SELECTED", "JOINED")
            and item["selection_outcome"] not in ("NOT_JOINED", "SELECTION_CANCELLED")
        )
        item["stage"] = (
            (item["round_name"] or "Interview")
            if item["stage_code"] == "ROUND"
            else jobs.stage_label(item, [])
        )
        if item["removed"]:
            item["stage"] = "Attachment removed"
        elif item["stage_code"] == "NOT_SELECTED" and item["rejected_round_name"]:
            item["stage"] += " · " + item["rejected_round_name"]
        yield item


def history(engine, cid):
    with engine.connect() as conn:
        begin_read(conn)
        f = origins(conn, cid)[cid]
        return dict(
            jobs=list(links(conn, cid)),
            applications=f.get("applications", []),
            method=f.get("method"),
        )


def score(job, p, f, past, required):
    target = terms(job["title"])
    role = any(related(target, terms(role)) for role in (p["job_title"], *f.get("roles", [])))
    skills = skill_names(p["skills_json"])
    matches = [s for s in skills if any(related(terms(s), r) for r in required)]
    previous = [j for j in past if j["job_id"] != job["id"] and not j["removed"]]
    similar = [j for j in previous if related(target, terms(j["title"]))]

    def rank(j):
        return {
            "ROUND": 4,
            "SELECTED": 4,
            "JOINED": 4,
            "COMPANY_SUBMISSION": 3,
            "SCREENING": 2,
        }.get(j["rejected_from_stage"] or j["stage_code"], 0)

    prior = max(similar, key=rank, default=None)
    direct = f.get("job") == job["id"] or job["id"] in f.get("jobs", ())
    domain = related(target, terms(p["primary_domain"]))
    # No demographic or generic office-word matches without professional evidence.
    facts = fit(job, p) if direct or prior or role or matches or domain else []
    reasons = []
    if direct:
        reasons.append(
            "Registered for this JD" if f.get("job") == job["id"] else "Applied for this JD"
        )
    if prior:
        reasons.append("Similar JD")
        stage = prior["rejected_from_stage"] or prior["stage_code"]
        if stage == "ROUND":
            reasons.append("Previously Interviewed")
        elif rank(prior) >= 2:
            reasons.append("Previously Screened")
    if role:
        reasons.append("Matching Role")
    if matches:
        reasons.append("Matching Skills")
    priority = 0
    if direct:
        priority = 1
    elif prior and rank(prior):
        priority = 2
    elif role or matches:
        priority = 3
    elif prior or (domain and len(facts) >= 2):
        priority = 4
        reasons.extend(facts)
    prior = prior or next(iter(previous), None)
    return dict(
        priority=priority,
        reasons=reasons,
        skills=(matches + [s for s in skills if s not in matches])[:4],
        matched=matches[:4],
        previous=dict(title=prior["title"], stage=prior["stage"]) if prior else None,
        active_count=sum(j["active"] for j in past),
        score=len(facts)
        + 4 * int(role)
        + min(6, len(matches) * 2)
        + (rank(prior) if similar else 0),
    )


def page(engine, job_id, filters):
    with engine.connect() as conn:
        begin_read(conn)
        job = one(conn, "job_descriptions", job_id)
        job["locations"] = {
            s.strip().casefold() for s in re.split("[,;/]", job["location"] or "") if s.strip()
        }
        required = [t for s in skill_names(job["skills_json"]) if (t := terms(s))]
        past = defaultdict(list)
        options = {}
        for link in links(conn):
            past[link["candidate_id"]].append(link)
            if link["job_id"] != job_id and not link["removed"]:
                options[link["job_id"]] = (
                    link["title"] + " · " + link["company_name"] + " · " + link["jd_code"]
                )
        evidence = origins(conn)
        sql = """SELECT c.id,c.full_name,c.job_title,c.current_city,c.experience_years,
        c.expected_salary_inr,c.expected_salary_period,c.expected_salary_basis,c.availability,
        c.preferred_cities_json,c.skills_json,c.qualification,c.primary_domain,c.source,c.is_active,
        CASE WHEN c.legacy_postgres_id IS NOT NULL AND c.source='OTHER' THEN
          json_extract(c.source_json,'$.source') END AS legacy_source,
        e.allocation_eligibility FROM candidates c
        JOIN v_candidate_allocation_eligibility e ON e.candidate_id=c.id
        WHERE (c.is_active=1 OR c.id IN (
           SELECT candidate_id FROM jd_candidates WHERE job_id=:job))"""
        args = {"job": job_id}
        keyword = filters.q
        if re.fullmatch(r"[+\d\s().-]+", keyword):
            keyword = re.sub(r"\D", "", keyword)
        for i, term in enumerate(re.findall(r'"([^"\n]+)"|([^\s,]+)', keyword)[:30]):
            args[f"q{i}"] = candidates._like(term[0] or term[1])
            sql += f""" AND (lower(c.full_name)||' '||coalesce(c.search_text,'')||' '||
                coalesce(c.phone_normalized,'')||' '||coalesce(c.phone,'')||' '||
                lower(coalesce(c.email,''))||' '||
                lower(coalesce(c.job_title,''))||' '||lower(c.skills_json)||' '||
                lower(coalesce(c.current_city,''))||
                ' '||lower(c.preferred_cities_json)) LIKE :q{i} ESCAPE '\\'"""
        counts = dict(recommended=0, linked=0, all=0)
        sources = set()
        size = filters.page_size
        limit = size * filters.page
        # Keep only the best rows through the requested page, never a full ranked directory.
        best = []
        for row in conn.execute(text(sql), args).mappings():
            p = dict(row)
            cid = p["id"]
            f = evidence.get(cid, {})
            original = p.pop("legacy_source")
            channel = (
                f.get("channel")
                or (original if isinstance(original, str) and 0 < len(original) <= 100 else None)
                or (
                    "Manual Registration"
                    if p["source"] == "MANUAL"
                    else LABELS.get(p["source"], "Other")
                )
            )
            if channel == "Foundit" and f.get("portal") == "Naukri":
                channel = "Naukri"
            labels = {s for s in (channel, f.get("portal")) if s}
            sources.update(labels)
            if filters.source and filters.source not in labels:
                continue
            entries = past.get(cid, [])
            if filters.previous and not any(
                j["job_id"] == filters.previous and not j["removed"] for j in entries
            ):
                continue
            this = next((j for j in entries if j["job_id"] == job_id), None)
            removed = bool(this and this["removed"])
            linked = bool(this and not removed)
            status = unified.eligibility_value(p["allocation_eligibility"], p)
            allowed = status["can_allocate"]
            availability = (
                "restricted"
                if not allowed
                else "available"
                if p["availability"] == "AVAILABLE"
                else "confirm"
            )
            if filters.availability and filters.availability not in (
                availability,
                "eligible" if allowed and not this else "",
            ):
                continue
            match = score(job, p, f, entries, required)
            recommended = bool(
                match["priority"] and not this and allowed and job_id not in f.get("rejected", ())
            )
            counts["all"] += 1
            counts["linked"] += linked
            counts["recommended"] += recommended
            if (
                filters.tab == "linked"
                and not linked
                or filters.tab == "recommended"
                and not recommended
            ):
                continue
            for k in ("skills_json", "preferred_cities_json", "qualification", "primary_domain"):
                p.pop(k)
            key = (
                (-(match["priority"] or 5), match["score"], cid)
                if filters.tab == "recommended"
                else (match["priority"] == 1, cid)
            )
            if len(best) == limit and key <= best[0][0]:
                continue
            item = dict(
                **p,
                **match,
                channel=channel,
                portal=f.get("portal"),
                method=f.get("method"),
                linked=linked,
                removed=removed,
                can_allocate=allowed,
                current_stage=this["stage"] if linked else None,
            )
            if len(best) < limit:
                heapq.heappush(best, (key, item))
            else:
                heapq.heapreplace(best, (key, item))
        total = counts[filters.tab]
        number = min(filters.page, max(1, (total + size - 1) // size))
        items = [item for _, item in sorted(best, reverse=True)[(number - 1) * size :]]
        return dict(
            items=items,
            page=number,
            page_size=size,
            total=total,
            counts=counts,
            sources=sorted(sources),
            previous=[dict(id=k, label=v) for k, v in sorted(options.items(), key=lambda a: a[1])],
        )
