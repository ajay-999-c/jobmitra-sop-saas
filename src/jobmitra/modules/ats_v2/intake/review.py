"""All decisions and canonical business writes share the V12 writer transaction."""

import hashlib
from typing import Literal
from uuid import UUID, uuid5

from pydantic import Field
from sqlalchemy import text

from .. import candidate_profiles as profiles
from .. import jobs, request_receipts, resumes, unified
from ..common import AtsError
from ..database import transaction
from . import extraction, matching, queue

EXCLUDE = {"draft", "hold", "non_candidate"}
FINAL = {"ADDED_TO_JD", "REJECTED_FOR_JD", "NOT_A_CANDIDATE"}


class Decision(profiles.Strict):
    action: Literal[
        "draft",
        "hold",
        "non_candidate",
        "add",
        "talent",
        "link",
        "update",
        "resume",
        "reject",
        "next",
    ]
    revision: int = Field(ge=1)
    actor_name: str = Field(min_length=1, max_length=120, pattern=r"\S")
    confirmed: bool = False
    release: bool | None = None
    candidate_id: int | None = None
    job_id: int | None = None
    attachment_id: int | None = None
    profile_revision: str | None = None
    category: str
    source: str
    changes: dict[str, str] = Field(default_factory=dict, max_length=40)
    approved: list[str] = Field(default_factory=list, max_length=40)
    resolution: str = Field(default="", max_length=1000)
    notice_verified: bool = False


def correct(item, d):
    if d.category not in extraction.CATEGORIES or d.source not in extraction.SOURCES:
        raise AtsError("Check category and source.")
    item.setdefault("original", dict(category=item["category"], source=item["source"]))
    for name, value in (("category", d.category), ("source", d.source)):
        if item[name] != value:
            item["corrections"][name] = value
        item[name] = value
    for key, raw in d.changes.items():
        if key not in extraction.FIELDS or len(raw) > 1000:
            raise AtsError("Invalid field.")
        raw = raw.strip()
        if not raw:
            item["fields"].pop(key, None)
        else:
            value = raw
            if key in extraction.LISTS:
                value = extraction.normalize(key, raw)
            if key in extraction.CORE:
                value = getattr(profiles.CompletePatch(**{key: value}), key)
                if key.endswith("_salary_inr"):
                    value = float(value)
            elif key.startswith("alternative_"):
                try:
                    value = extraction.normalize(key, raw)
                except ValueError:
                    raise AtsError("Check the alternative contact.") from None
            elif key == "relevant_experience":
                try:
                    value = float(raw)
                except ValueError:
                    raise AtsError("Use numeric relevant experience.") from None
                if not 0 <= value <= 100:
                    raise AtsError("Check relevant experience.")
            item["fields"][key] = value
        item["corrections"][key] = raw
    item["keys"] = list(matching.identities(item))


def details(conn, box, aid, changes=None):
    row = queue.get(conn, box, aid)
    item = row["payload"]
    if item.get("failed"):
        raise AtsError("Retry this failed application from the queue.")
    if changes:
        if changes.revision != row["revision"]:
            raise AtsError("Reload the updated application.", 409)
        correct(item, changes)
    result = matching.compare(
        conn,
        [dict(item, id=aid, candidate_id=row["candidate_id"])],
        mailbox_key=box.key,
        details=True,
        restricted=getattr(box, "restricted", False),
    )[0]
    snapshots = profiles.comparison_profiles(conn, [m["id"] for m in result["matches"]])
    versions = {}
    if snapshots:
        for version in conn.execute(
            text("""SELECT candidate_id,id,resume_kind,is_current,created_at
            FROM candidate_resumes WHERE candidate_id=ANY(:ids) AND resume_kind='ORIGINAL'
            ORDER BY id DESC"""),
            {"ids": list(snapshots)},
        ).mappings():
            versions.setdefault(version["candidate_id"], []).append(dict(version))
    for match in result["matches"]:
        match["versions"] = versions.get(match["id"], [])
        profile = snapshots[match["id"]]
        match["profile"] = {
            k: v
            for k, v in profile["candidate"].items()
            if k in extraction.FIELDS or k in {"candidate_code", "is_active"}
        }
        match["revision"] = profile["revision"]
    history = conn.execute(
        text("""SELECT actor,recorded,action,details->>'job_id' AS job_id
        FROM intake_decisions WHERE application_id=:id ORDER BY revision DESC"""),
        {"id": aid},
    )
    return dict(
        id=aid,
        revision=row["revision"],
        status=row["status"],
        candidate_id=row["candidate_id"],
        item={k: v for k, v in item.items() if k not in {"keys", "context"}},
        message=None if changes else box.message(row["gmail_id"]),
        comparison=result,
        jobs=matching.rank(item, matching.active(conn)),
        history=[dict(h) for h in history.mappings()],
    )


def selected(item, attachment_id):
    for f in item["files"]:
        if f["id"] == attachment_id and f["review"] in {"RESUME", "AMBIGUOUS"}:
            return f
    raise AtsError("Choose a reviewed, readable resume.")


def business(conn, engine, row, item, d, key, role, box, settings, paths, comparison):
    action = d.action
    cid = row["candidate_id"]
    if action in EXCLUDE:
        if cid and action == "non_candidate":
            raise AtsError("This application is already linked.")
        return (
            {"hold": "ON_HOLD", "draft": row["status"], "non_candidate": "NOT_A_CANDIDATE"}[action],
            cid,
            None,
        )
    if not d.confirmed:
        raise AtsError("Confirm this decision before saving.")
    if d.category not in extraction.CATEGORIES[:4]:
        raise AtsError("Classify this as a candidate application before saving.")
    if cid and d.candidate_id != cid:
        raise AtsError("Keep the previously linked candidate.", 409)
    if action in ("link", "update", "resume") and not d.candidate_id:
        raise AtsError("Choose an existing candidate first.")
    if action in ("add", "reject"):
        if not d.job_id:
            raise AtsError("Choose an active JD.")
        job = conn.execute(
            text("""SELECT j.id FROM job_descriptions j JOIN companies c
          ON c.id=j.company_id WHERE j.id=:j AND j.status='ACTIVE' AND c.is_active=1
          FOR UPDATE OF j,c"""),
            {"j": d.job_id},
        ).first()
        if not job:
            raise AtsError("JD is no longer active. Reload suggestions.", 409)
    if (
        comparison["status"] in ("POSSIBLE_DUPLICATE", "CONFLICTING_IDENTITY")
        or any(
            e["conflict"] and k not in item["corrections"]
            for k, ev in item["evidence"].items()
            for e in ev
        )
    ) and len(d.resolution.strip()) < 10:
        raise AtsError("Record how the duplicate or conflicting evidence was resolved.", 409)
    allowed = {m["id"] for m in comparison["matches"]}
    f = item["fields"]
    core = {k: v for k, v in f.items() if k in extraction.CORE}
    digest = hashlib.sha256(f"{box.key}:{row['gmail_id']}:{row['slot']}".encode()).hexdigest()
    child = uuid5(key, "profile")
    if d.candidate_id:
        cid = d.candidate_id
        if cid not in allowed and cid != row["candidate_id"]:
            raise AtsError("Recheck the candidate match.", 409)
        if comparison["status"] == "EXISTING_CANDIDATE" and not any(
            m["id"] == cid and set(m["reasons"]) & {"phone", "email", "candidate_code"}
            for m in comparison["matches"]
        ):
            raise AtsError("An exact identity match exists. Resolve it before linking.", 409)
        if profiles._state(conn, cid)["revision"] != d.profile_revision:
            raise AtsError("Candidate profile changed. Reload before saving.", 409)
        if action == "update":
            if not d.approved or not set(d.approved) <= core.keys():
                raise AtsError("Select specific profile fields to update.")
            changes = {k: core[k] for k in d.approved}
            review = profiles.Review(
                idempotency_key=child,
                actor_name=d.actor_name,
                expected_revision=d.profile_revision,
                changes=changes,
                approved_fields=d.approved,
                source_digest=digest,
                notice_days_verified=d.notice_verified,
            )
            profiles.save(engine, cid, review, role, connection=conn)
    else:
        if comparison["status"] in ("EXISTING_CANDIDATE", "CONFLICTING_IDENTITY"):
            raise AtsError("Link or resolve the existing candidate before registering.", 409)
        if "notice_days" in core and not d.notice_verified:
            raise AtsError("Verify notice days.")
        person = profiles.CompleteCreate(**core, source="EMAIL")
        if profiles.matches(conn, person):
            raise AtsError("A matching candidate was just registered.", 409)
        extra = profiles.Extra()
        if person.experience_years is not None:
            months = person.experience_years * 12
            if abs(months - round(months)) < 1e-9:
                extra = profiles.Extra(experience_months=round(months))
        registration = profiles.Intake(
            extra=extra,
            idempotency_key=child,
            actor_name=d.actor_name,
            candidate=person,
            source_digest=digest,
            confirmed=True,
            separate_person_reason=d.resolution,
        )
        cid = profiles.intake(engine, registration, role, connection=conn)["candidate"]["id"]
    if action == "resume" and not d.attachment_id:
        raise AtsError("Select a resume version.")
    resume_id = None
    if d.attachment_id:
        if item["multiple"] and item["suggested_file"] != d.attachment_id:
            raise AtsError("Choose the source resume for this review record.")
        if d.candidate_id and action not in {"resume", "add", "talent", "next", "reject"}:
            raise AtsError("Save a new version separately for an existing candidate.")
        file = selected(item, d.attachment_id)
        existing = conn.execute(
            text("""SELECT id,candidate_id FROM candidate_resumes
           WHERE parsed_json::jsonb->>'sha256'=:sha AND resume_kind='ORIGINAL'"""),
            {"sha": file["sha256"]},
        ).all()
        if any(c != cid for _, c in existing):
            raise AtsError("Resume belongs to another candidate.", 409)
        if existing:
            resume_id = existing[0][0]
        else:
            raw = box.attachment(row["gmail_id"], file, settings.resume_max_bytes)
            token = request_receipts.set_key(str(uuid5(key, "resume")))
            try:
                result = resumes.upload_resume(
                    engine,
                    cid,
                    settings.ats_v2_resume_storage_root,
                    raw,
                    file["filename"],
                    settings.resume_max_bytes,
                    metadata={"intake_digest": digest},
                    connection=conn,
                    published=paths,
                )
                resume_id = result["id"]
            finally:
                request_receipts.request_key.reset(token)
    state = "SAVED_TO_DATABASE"
    if action == "add":
        unified.require_available(conn, cid)
        token = request_receipts.set_key(str(uuid5(key, "pool")))
        try:
            jobs.associate(conn, d.job_id, cid)
        finally:
            request_receipts.request_key.reset(token)
        state = "ADDED_TO_JD"
    elif action == "reject":
        state = "REJECTED_FOR_JD"
    return state, cid, resume_id


def decide(engine, box, settings, aid, d, role, key: UUID):
    fingerprint = request_receipts.digest("intake", [aid, role, d.model_dump(mode="json")])
    paths = []
    try:
        with transaction(engine) as conn:
            row = queue.get(conn, box, aid, True)
            prior = conn.execute(
                text("SELECT fingerprint,details FROM intake_decisions WHERE request_key=:k"),
                {"k": key},
            ).first()
            if prior:
                if prior[0] != fingerprint:
                    raise AtsError("Request ID was already used.", 409)
                return prior[1]["result"]
            if row["revision"] != d.revision or row["status"] in FINAL | {queue.FAILED, "IMPORTED"}:
                raise AtsError("This review changed or is complete. Reload before continuing.", 409)
            item = row["payload"]
            original_keys = set(item["keys"])
            correct(item, d)
            if d.release is not None:
                item["released"] = d.release
            if d.category not in extraction.CATEGORIES[:4] or d.action == "non_candidate":
                item["released"] = False
            comparison = matching.compare(
                conn, [dict(item, id=aid, candidate_id=row["candidate_id"])], mailbox_key=box.key
            )[0]
            state, cid, rid = business(
                conn, engine, row, item, d, key, role, box, settings, paths, comparison
            )
            if d.action in {"hold", "draft"}:
                item["draft"] = dict(
                    job_id=d.job_id, resolution=d.resolution, attachment_id=d.attachment_id
                )
            else:
                item.pop("draft", None)
            result = dict(
                id=aid, revision=d.revision + 1, candidate_id=cid, status=state, resume_id=rid
            )
            suggestions = matching.top(item, matching.active(conn))
            jid = d.job_id if d.action in {"add", "reject"} else None
            conn.execute(
                text("""UPDATE candidate_intake SET revision=revision+1,reviewer=:actor,
                status=:status,candidate_id=:candidate_id,job_id=:job,updated_at=now(),
                duplicate=:dup,payload=CAST(:data AS jsonb),suggestions=CAST(:jobs AS jsonb)
                WHERE id=:id"""),
                {
                    **result,
                    "actor": d.actor_name,
                    "job": jid,
                    "dup": comparison["status"],
                    "data": queue.JSON(item),
                    "jobs": queue.JSON(suggestions),
                },
            )
            queue.refresh_related(conn, box, original_keys.union(item["keys"]), {aid})
            audit = dict(
                result=result,
                gmail_id=row["gmail_id"],
                channel="Gmail Inbox",
                received=row["received"],
                applied_role=item["fields"].get("applied_role"),
                original_source=item["original"]["source"],
                released=item.get("released", False),
                job_id=jid,
                changes=d.changes,
                category=d.category,
                source=d.source,
                approved=d.approved,
                resolution=d.resolution,
                attachment=d.attachment_id,
                confirmed=d.confirmed,
            )
            conn.execute(
                text("""INSERT INTO intake_decisions
                (request_key,fingerprint,application_id,revision,action,actor,actor_role,details)
                VALUES (:key,:hash,:id,:revision,:action,:actor,:role,CAST(:audit AS jsonb))"""),
                dict(
                    key=key,
                    hash=fingerprint,
                    id=aid,
                    revision=d.revision + 1,
                    action=d.action,
                    actor=d.actor_name,
                    role=role,
                    audit=queue.JSON(audit),
                ),
            )
            return result
    except Exception:
        for path in paths:
            resumes.discard_unreferenced(engine, settings.ats_v2_resume_storage_root, path)
        raise
