"""Advisory role matching and batched identity lookups. No workflow mutations."""

import json
import re
from difflib import SequenceMatcher
from functools import lru_cache

from sqlalchemy import text

from .. import candidates, unified
from .extraction import CATEGORIES, RULES


def words(value):
    return " ".join(re.findall(r"[\w+#]+", str(value or "").casefold()))


def term(phrase, haystack):
    return bool(phrase and f" {phrase} " in f" {haystack} ")


def aliases(value, group):
    value = words(value)
    for name, others in RULES[group].items():
        if value in [name, *others]:
            return name
    return value


@lru_cache(maxsize=512)
def compile_job(serialized):
    j = json.loads(serialized)
    j["required"] = {aliases(k, "skills"): k for k in j["skills"] if words(k)}
    j["title_key"] = words(j["title"])
    return j


def active(conn):
    # Only immutable projections are cached. Closure and any changed scoring
    # inputs take effect on the next request without TTL or polling.
    rows = conn.execute(
        text("""SELECT j.id,j.jd_code,j.title,c.company_name,j.location,j.skills_json,
        j.experience_min,j.experience_max,j.salary_min_inr,j.salary_max_inr,
        j.salary_period,j.salary_basis,j.qualification FROM job_descriptions j JOIN companies c
        ON j.company_id=c.id WHERE j.status='ACTIVE' AND c.is_active=1 ORDER BY j.id""")
    ).mappings()
    keys = (
        "id",
        "jd_code",
        "title",
        "company_name",
        "location",
        "skills",
        "experience_min",
        "experience_max",
        "salary_min_inr",
        "salary_max_inr",
        "salary_period",
        "salary_basis",
        "qualification",
    )
    result = []
    for row in rows:
        job = dict(row, skills=json.loads(row["skills_json"] or "[]"))
        result.append(compile_job(json.dumps({k: job[k] for k in keys}, default=str)))
    return result


def score(item, j):
    f = item["fields"]
    role = words(f.get("applied_role") or f.get("preferred_role"))
    title = j["title_key"]
    ref = words(j["jd_code"])
    context = words(item.get("context"))
    explicit = term(ref, context) or term(ref, role)
    if explicit or (role and (term(title, role) or title == role)):
        role_score = 1
    elif role and aliases(role, "roles") == aliases(title, "roles"):
        role_score = 0.8
    elif term(title, context):
        role_score = 0.65
    elif role:
        role_score = (
            0.5 * len(set(role.split()) & set(title.split())) / max(1, len(set(title.split())))
        )
    else:
        role_score = None
    current = words(f.get("job_title"))
    if current:
        related = aliases(current, "roles") == aliases(title, "roles")
        overlap = len(set(current.split()) & set(title.split())) / max(1, len(set(title.split())))
        role_score = max(role_score or 0, 0.7 if related else 0.45 * overlap)
    required = j["required"]
    have = {aliases(s, "skills") for s in f.get("skills", [])}
    matched = [n for k, n in required.items() if k in have]
    missing = [n for k, n in required.items() if k not in have]
    skills = len(matched) / len(required) if required and have else None
    years = f.get("experience_years")
    lo, hi = j["experience_min"], j["experience_max"]
    exp = (
        None
        if years is None or (lo is None and hi is None)
        else ((lo is None or years >= lo) and (hi is None or years <= hi))
    )
    cities = [*f.get("preferred_cities", []), f.get("current_city")]
    locations = [words(x) for x in cities if x]
    location = (
        any(term(x, words(j["location"])) or term(words(j["location"]), x) for x in locations)
        if locations and j["location"]
        else None
    )
    amount = f.get("expected_salary_inr")
    salary = None
    basis = f.get("expected_salary_basis", "UNKNOWN")
    if (
        amount is not None
        and f.get("expected_salary_period")
        and j["salary_period"]
        and j["salary_max_inr"] is not None
        and (basis == j["salary_basis"] or "UNKNOWN" in (basis, j["salary_basis"]))
    ):
        wanted = amount * (12 if f["expected_salary_period"] == "MONTHLY" else 1)
        budget = float(j["salary_max_inr"]) * (12 if j["salary_period"] == "MONTHLY" else 1)
        salary = wanted <= budget
    qualification = None
    if j["qualification"] and f.get("qualification"):
        q = words(f["qualification"])
        qualification = term(q, words(j["qualification"])) or term(words(j["qualification"]), q)
    factors = dict(
        role=role_score,
        skills=skills,
        experience=exp,
        location=location,
        salary=salary,
        qualification=qualification,
    )
    weights = RULES["weights"]
    points = sum(weights[k] * v for k, v in factors.items() if v is not None)
    coverage = sum(weights[k] for k, v in factors.items() if v is not None)
    return {
        **{
            k: j[k]
            for k in (
                "id",
                "jd_code",
                "title",
                "company_name",
                "location",
                "experience_min",
                "experience_max",
            )
        },
        "score": round(points),
        "coverage": coverage,
        "exact_reference": explicit,
        "matched": matched,
        "missing": missing if have else [],
        "factors": factors,
        "conflicts": [
            k for k in ("experience", "location", "salary", "qualification") if factors[k] is False
        ],
        "suggest": item["category"] in CATEGORIES[:4] and bool(role_score or matched),
    }


def rank(item, jds):
    ranked = [score(item, j) for j in jds]
    return sorted(ranked, key=lambda r: (not r["exact_reference"], -r["score"], r["id"]))


def top(item, jds):
    return [r for r in rank(item, jds) if r["suggest"]][:5]


def identities(item):
    f = item["fields"]
    values = {}
    for k in ("phone", "alternative_phone", "email", "alternative_email", "candidate_code"):
        if f.get(k):
            key = "phone" if "phone" in k else "email" if "email" in k else k
            value = candidates.normalized_phone(f[k]) if key == "phone" else f[k].casefold()
            values[key + ":" + value] = key
    for file in item["files"]:
        if file["id"] == item["suggested_file"] and file["sha256"]:
            values["resume:" + file["sha256"]] = "resume"
    if f.get("full_name") and f.get("current_employer"):
        values["name/company:" + words(f["full_name"] + " " + f["current_employer"])] = (
            "name/company"
        )
    return values


def compare(conn, items, *, mailbox_key=None, history=True, details=False, restricted=False):
    """One bounded matching query per source for a batch of intake items."""
    keys = [identities(i) for i in items]

    def values(k):
        return list({v.split(":", 1)[1] for d in keys for v in d if d[v] == k})

    params = dict(
        phones=values("phone"),
        emails=values("email"),
        codes=values("candidate_code"),
        hashes=values("resume"),
        companies=[
            i["fields"].get("current_employer", "").lower()
            for i in items
            if i["fields"].get("current_employer")
        ],
    )
    rows = (
        conn.execute(
            text("""SELECT c.id,c.full_name,c.candidate_code,c.phone_normalized,
      c.email_normalized,c.current_employer,r.digest FROM candidates c LEFT JOIN
      (SELECT candidate_id,parsed_json::jsonb->>'sha256' AS digest FROM candidate_resumes
       WHERE parsed_json::jsonb->>'sha256'=ANY(:hashes)) r ON r.candidate_id=c.id
      WHERE c.email_normalized=ANY(:emails) OR c.phone_normalized=ANY(:phones)
      OR lower(c.candidate_code)=ANY(:codes) OR lower(c.current_employer)=ANY(:companies)
      OR r.digest IS NOT NULL"""),
            params,
        )
        .mappings()
        .all()
    )
    previous = []
    if history:
        if not mailbox_key:
            raise ValueError("Intake history requires a mailbox")
        previous = (
            conn.execute(
                text("""SELECT id,status,candidate_id,received,payload->'keys' AS identifiers
            FROM candidate_intake WHERE mailbox_key=:mailbox
            AND payload->'keys' ?| CAST(:keys AS text[])
            AND status<>'NOT_A_CANDIDATE'
            AND (:restricted=0 OR payload->>'released'='true')"""),
                {
                    "mailbox": mailbox_key,
                    "restricted": int(restricted),
                    "keys": list({k for d in keys for k in d}),
                },
            )
            .mappings()
            .all()
        )
    results = []
    for item, lookup in zip(items, keys, strict=True):
        matched = {}
        for row in rows:
            checks = {
                "phone": row["phone_normalized"],
                "email": row["email_normalized"],
                "candidate_code": (row["candidate_code"] or "").casefold(),
                "resume": row["digest"],
            }
            reasons = {k for k, v in checks.items() if v and k + ":" + v in lookup}
            f = item["fields"]
            if (
                f.get("full_name")
                and f.get("current_employer")
                and words(row["current_employer"]) == words(f["current_employer"])
                and SequenceMatcher(None, words(row["full_name"]), words(f["full_name"])).ratio()
                >= 0.82
            ):
                reasons.add("name/company")
            if reasons:
                matched.setdefault(row["id"], set()).update(reasons)
        prior = []
        for old in previous:
            overlap = lookup.keys() & set(old["identifiers"])
            if old["id"] != item.get("id") and overlap:
                reasons = sorted({lookup[k] for k in overlap})
                prior.append(
                    dict(
                        id=old["id"],
                        status=old["status"],
                        received=old["received"],
                        reasons=reasons,
                    )
                )
                if old["candidate_id"]:
                    matched.setdefault(old["candidate_id"], set()).add("previous application")
        if item.get("candidate_id"):
            matched.setdefault(item["candidate_id"], set()).add("linked application")
        strong = [cid for cid, why in matched.items() if why & {"email", "phone", "candidate_code"}]
        status = (
            "CONFLICTING_IDENTITY"
            if len(strong) > 1
            else "EXISTING_CANDIDATE"
            if strong
            else "POSSIBLE_DUPLICATE"
            if matched or prior
            else "NEW_CANDIDATE"
        )
        results.append(
            dict(
                status=status,
                matches=[dict(id=cid, reasons=sorted(v)) for cid, v in matched.items()],
                previous=prior,
            )
        )
    if details:
        ids = {m["id"] for result in results for m in result["matches"]}
        eligibility = unified.eligibility_many(conn, list(ids))
        participation = candidates.participation_many(conn, list(ids))
        for result in results:
            for m in result["matches"]:
                m.update(eligibility[m["id"]])
                m["memberships"] = [
                    {
                        k: j[k]
                        for k in ("job_id", "title", "jd_code", "stage_code", "attachment_removed")
                    }
                    for j in participation.get(m["id"], [])
                ]
    return results
