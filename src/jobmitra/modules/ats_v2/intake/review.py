"""All decisions and canonical business writes share the V12 writer transaction."""

import hashlib
import re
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
PENDING = {queue.PENDING, queue.DUP, "ON_HOLD"}
IDENTITY = {"full_name", "phone", "email", "candidate_code"}


class AttachmentChoice(profiles.Strict):
    file_id: int
    choice: Literal["same", "different", "exclude"]
    revision: int | None = None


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
    actor_name: str = Field(default="ATS reviewer", min_length=1, max_length=120, pattern=r"\S")
    confirmed: bool = False
    candidate_id: int | None = None
    job_id: int | None = None
    job_ids: list[int] = Field(default_factory=list, max_length=100)
    confirm_updates: bool = False
    attachment_id: int | None = None
    attachments: list[AttachmentChoice] = Field(default_factory=list)
    identity_choice: Literal["new", "link"] | None = None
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
    )[0]
    snapshots = profiles.comparison_profiles(conn, [m["id"] for m in result["matches"]])
    for match in result["matches"]:
        profile = snapshots[match["id"]]
        match["profile"] = {
            k: v
            for k, v in profile["candidate"].items()
            if k in extraction.FIELDS or k in {"candidate_code", "is_active"}
        }
        match["revision"] = profile["revision"]
    ranked = (
        matching.rank(item, matching.active(conn))
        if (item["category"] in extraction.CATEGORIES[:4] and row["status"] in PENDING)
        else []
    )
    if changes:
        return dict(id=aid, candidate_id=row["candidate_id"], comparison=result, jobs=ranked)
    history = conn.execute(
        text("""SELECT actor,recorded,action,details->>'job_id' AS job_id,
        details->'jobs' AS jobs,details->>'previous_status' AS previous_status,
        details->'result'->>'status' AS status
        FROM intake_decisions WHERE application_id=:id ORDER BY revision DESC"""),
        {"id": aid},
    )
    return dict(
        id=aid,
        revision=row["revision"],
        status=row["status"],
        candidate_id=row["candidate_id"],
        siblings=[
            dict(
                file_id=r["payload"]["suggested_file"],
                revision=r["revision"],
                status=r["status"],
                id=r["id"],
                name=r["payload"]["fields"].get("full_name"),
            )
            for r in siblings(conn, box, row)
            if r["status"] in PENDING and not r["candidate_id"]
        ],
        registered=conn.scalar(
            text("SELECT created_at FROM candidates WHERE id=:id"), {"id": row["candidate_id"]}
        )
        if row["candidate_id"]
        else None,
        item={k: v for k, v in item.items() if k not in {"keys", "context"}},
        message=box.message(row["gmail_id"]),
        comparison=result,
        jobs=ranked,
        history=[dict(h) for h in history.mappings()],
    )


def selected(item, attachment_id):
    for f in item["files"]:
        if f["id"] == attachment_id and f["review"] in {"RESUME", "AMBIGUOUS"}:
            return f
    raise AtsError("Choose a reviewed, readable resume.")


def siblings(conn, box, row):
    if not row["payload"].get("multiple"):
        return []
    return (
        conn.execute(
            text("""SELECT id,revision,status,payload,candidate_id FROM candidate_intake
      WHERE mailbox_key=:box AND gmail_id=:mid AND id<>:aid ORDER BY id"""),
            dict(box=box.key, mid=row["gmail_id"], aid=row["id"]),
        )
        .mappings()
        .all()
    )


def merge_changes(profile, core, approved):
    if set(approved) & IDENTITY or not set(approved) <= core.keys():
        raise AtsError("Approve professional fields only. Keep the existing identity.")
    changes = {}
    for k in approved:
        value = core[k]
        if value is None or not str(value).strip() or value == []:
            raise AtsError("Empty values cannot replace profile information.")
        old = profile.get(k)
        if k in {"skills", "qualification", "preferred_cities"}:

            def parts(v):
                return v if isinstance(v, list) else re.split(r"[,;\n]", v or "")

            unique = {}
            for token in parts(old) + parts(value):
                if token.strip():
                    unique.setdefault(token.strip().casefold(), token.strip())
            value = list(unique.values())
            if not value:
                raise AtsError("Choose a non-empty professional value.")
            if k == "qualification":
                value = ", ".join(value)
        if value != old:
            changes[k] = value
    return changes


def conflicts(item):
    return any(
        e["conflict"]
        and k in IDENTITY | {"alternative_email", "alternative_phone"}
        and k not in item["corrections"]
        for k, ev in item["evidence"].items()
        for e in ev
    )


def resolution(item, d, comparison):
    status = comparison["status"]
    if d.identity_choice and d.identity_choice != ("link" if d.candidate_id else "new"):
        raise AtsError("Review the selected candidate again.", 409)
    note = d.resolution.strip()
    if note or status == "CONFLICTING_IDENTITY" or conflicts(item):
        if len(note) < 5:
            raise AtsError(
                "Enter at least 5 characters in Resolution Remarks to confirm the identity.",
                409,
                code="INTAKE_IDENTITY_REQUIRED",
            )
        return note
    if d.identity_choice:
        if d.identity_choice == "new" and comparison["matches"]:
            return "Reviewer explicitly chose a separate person after checking possible matches."
        return (
            "Reviewer linked candidate #" + str(d.candidate_id)
            if d.candidate_id
            else "Reviewer confirmed a new profile after comparing applications."
        )
    if status == "POSSIBLE_DUPLICATE":
        raise AtsError(
            "Confirm the matching profile or choose a new candidate.",
            409,
            code="INTAKE_IDENTITY_REQUIRED",
        )
    return note


def save_file(conn, engine, box, settings, row, file, cid, key, digest, paths):
    existing = conn.execute(
        text("""SELECT id,candidate_id FROM candidate_resumes
        WHERE parsed_json::jsonb->>'sha256'=:sha AND resume_kind='ORIGINAL'
        ORDER BY id"""),
        {"sha": file["sha256"]},
    ).all()
    if any(c != cid for _, c in existing):
        raise AtsError("Resume belongs to another candidate.", 409)
    if existing:
        return existing[0][0]
    raw = box.attachment(row["gmail_id"], file, settings.resume_max_bytes)
    token = request_receipts.set_key(str(uuid5(key, "resume:" + str(file["id"]))))
    try:
        return resumes.upload_resume(
            engine,
            cid,
            settings.ats_v2_resume_storage_root,
            raw,
            file["filename"],
            settings.resume_max_bytes,
            metadata={"intake_digest": digest},
            connection=conn,
            published=paths,
        )["id"]
    finally:
        request_receipts.request_key.reset(token)


def related_files(conn, engine, box, settings, row, item, d, cid, key, digest, paths, role):
    others = {
        r["payload"]["suggested_file"]: r
        for r in siblings(conn, box, row)
        if r["status"] in PENDING and not r["candidate_id"]
    }
    if set(others) != {c.file_id for c in d.attachments}:
        raise AtsError("Review each other attachment before saving.", 409)
    same = [
        dict(others[a.file_id]["payload"], id=others[a.file_id]["id"])
        for a in d.attachments
        if a.choice == "same"
    ]
    matches = iter(matching.compare(conn, same, mailbox_key=box.key, history=False) if same else [])
    seen = {d.attachment_id}
    linked = []
    for choice in d.attachments:
        fid = choice.file_id
        if fid in seen or fid == item["suggested_file"]:
            raise AtsError("Review each attachment once.")
        seen.add(fid)
        file = selected(item, fid)
        other = others[fid]
        if other["revision"] != choice.revision:
            raise AtsError("Attachment review changed. Reload before saving.", 409)
        if other["payload"].get("completed"):
            raise AtsError("Attachment already reviewed.", 409)
        if choice.choice == "different":
            continue
        payload = other["payload"]
        rid = None
        if choice.choice == "same":
            match = next(matches)
            if conflicts(payload) or any(
                m["id"] != cid
                and set(m["reasons"]) & {"email", "phone", "candidate_code", "resume"}
                for m in match["matches"]
            ):
                raise AtsError("Conflicting identity on another resume. Review it separately.", 409)
            for kind in ("phone", "email", "candidate_code"):
                a = {v for v in item["keys"] if v.startswith(kind + ":")}
                b = {v for v in payload["keys"] if v.startswith(kind + ":")}
                if a and b and not a.intersection(b):
                    raise AtsError(
                        "Different contact details. Review the attachments separately.", 409
                    )
            rid = save_file(conn, engine, box, settings, row, file, cid, key, digest, paths)
            linked.append(rid)
        state = "SAVED_TO_DATABASE" if rid else "NOT_A_CANDIDATE"
        payload.update(completed=True, resume_id=rid, reviewed_with=row["id"])
        payload.pop("draft", None)
        conn.execute(
            text("""UPDATE candidate_intake SET payload=CAST(:data AS jsonb),
            candidate_id=:cid,status=:status,revision=revision+1,reviewer=:actor,updated_at=now()
            WHERE id=:aid"""),
            dict(
                data=queue.JSON(payload),
                cid=cid if rid else None,
                status=state,
                actor=d.actor_name,
                aid=other["id"],
            ),
        )
        details = dict(
            result=dict(status=state, resume_id=rid, candidate_id=cid if rid else None),
            previous_status=other["status"],
            channel="Gmail Inbox",
            gmail_id=row["gmail_id"],
            attachment=fid,
            reviewed_with=row["id"],
            resolution=choice.choice,
        )
        conn.execute(
            text("""INSERT INTO intake_decisions
            (request_key,fingerprint,application_id,revision,action,actor,actor_role,details)
            VALUES (:key,:fp,:aid,:revision,:action,:actor,:role,CAST(:details AS jsonb))"""),
            dict(
                key=uuid5(key, "attachment:" + str(fid)),
                fp=request_receipts.digest("attachment", details),
                aid=other["id"],
                revision=other["revision"] + 1,
                action=choice.choice,
                actor=d.actor_name,
                role=role,
                details=queue.JSON(details),
            ),
        )
    return linked


def business(conn, engine, row, item, d, key, role, box, settings, paths, comparison):
    action = d.action
    chosen = d.job_ids or ([d.job_id] if d.job_id else [])
    if (d.job_ids and d.job_id is not None) or len(set(chosen)) != len(chosen):
        raise AtsError("Select each JD only once.")
    cid = row["candidate_id"]
    if action in EXCLUDE:
        if cid and action == "non_candidate":
            raise AtsError("This application is already linked.")
        return (
            {"hold": "ON_HOLD", "draft": row["status"], "non_candidate": "NOT_A_CANDIDATE"}[action],
            cid,
            None,
            [],
        )
    if not d.confirmed:
        raise AtsError("Confirm this decision before saving.")
    if d.category not in extraction.CATEGORIES[:4]:
        raise AtsError("Classify this as a candidate application before saving.")
    if cid and d.candidate_id != cid:
        raise AtsError("Keep the previously linked candidate.", 409)
    if action in ("link", "update", "resume") and not d.candidate_id:
        raise AtsError("Choose an existing candidate first.")
    outcomes = []
    if action in ("add", "reject"):
        if not chosen:
            raise AtsError("Choose an active JD.")
        active = dict(
            conn.execute(
                text("""
            SELECT j.id,j.jd_code FROM job_descriptions j JOIN companies c ON c.id=j.company_id
            WHERE j.id=ANY(:ids) AND j.status='ACTIVE' AND c.is_active=1
            ORDER BY j.id FOR UPDATE OF j,c"""),
                {"ids": chosen},
            ).all()
        )
        missing = [str(j) for j in chosen if j not in active]
        if missing:
            raise AtsError("JD no longer active. Review selection #" + ", #".join(missing), 409)
        if d.candidate_id:
            members = conn.scalars(
                text("""SELECT job_id FROM jd_candidates
              WHERE candidate_id=:cid AND job_id=ANY(:ids)"""),
                {"cid": d.candidate_id, "ids": chosen},
            ).all()
            if members:
                raise AtsError("Already Added · " + ", ".join(active[j] for j in members), 409)
            if action == "add":
                unified.require_available(conn, d.candidate_id)
    elif chosen:
        raise AtsError("Choose Save & Add to JD for the selected jobs.")
    note = resolution(item, d, comparison)
    item["resolution"] = note
    allowed = {m["id"] for m in comparison["matches"]}
    f = item["fields"]
    core = {k: v for k, v in f.items() if k in extraction.CORE}
    digest = hashlib.sha256(f"{box.key}:{row['gmail_id']}:{row['slot']}".encode()).hexdigest()
    child = uuid5(key, "profile")
    if d.candidate_id:
        cid = d.candidate_id
        if cid not in allowed and cid != row["candidate_id"]:
            raise AtsError("Recheck the candidate match.", 409, code="INTAKE_IDENTITY_REQUIRED")
        if comparison["status"] in {"EXISTING_CANDIDATE", "CONFLICTING_IDENTITY"} and not any(
            m["id"] == cid and set(m["reasons"]) & {"phone", "email", "candidate_code"}
            for m in comparison["matches"]
        ):
            raise AtsError(
                "An exact identity match exists. Resolve it before linking.",
                409,
                code="INTAKE_IDENTITY_REQUIRED",
            )
        profile = profiles._state(conn, cid)
        if profile["revision"] != d.profile_revision:
            raise AtsError("Candidate profile changed. Reload before saving.", 409)
        if action == "update" or d.approved:
            if action != "update" and not d.confirm_updates:
                raise AtsError("Confirm individual profile changes before saving.")
            if not d.approved or not set(d.approved) <= core.keys():
                raise AtsError("Select specific profile fields to update.")
            changes = merge_changes(profile["candidate"], core, d.approved)
            if not changes:
                raise AtsError("No new profile values selected.")
            extra = profiles.Extra()
            approved = list(d.approved)
            if "experience_years" in changes:
                months = changes["experience_years"] * 12
                if abs(months - round(months)) > 1e-8:
                    raise AtsError("Enter experience in whole months expressed as years.")
                extra = profiles.Extra(experience_months=round(months))
                approved.append("extra:experience_months")
            review = profiles.Review(
                extra=extra,
                idempotency_key=child,
                actor_name=d.actor_name,
                expected_revision=d.profile_revision,
                changes=changes,
                approved_fields=approved,
                source_digest=digest,
                notice_days_verified=d.notice_verified,
            )
            profiles.save(engine, cid, review, role, connection=conn)
    else:
        if d.approved:
            raise AtsError("Choose a profile before approving updates.")
        if comparison["status"] in ("EXISTING_CANDIDATE", "CONFLICTING_IDENTITY"):
            raise AtsError(
                "Link or resolve the existing candidate before registering.",
                409,
                code="INTAKE_IDENTITY_REQUIRED",
            )
        if "notice_days" in core and not d.notice_verified:
            raise AtsError("Verify notice days.")
        person = profiles.CompleteCreate(**core, source="EMAIL")
        if profiles.matches(conn, person):
            raise AtsError(
                "A matching candidate was just registered.", 409, code="INTAKE_IDENTITY_REQUIRED"
            )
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
            separate_person_reason=note,
        )
        cid = profiles.intake(engine, registration, role, connection=conn)["candidate"]["id"]
    if action == "resume" and not d.attachment_id:
        raise AtsError("Select a resume version.")
    file = None
    if d.attachment_id:
        if item["multiple"] and item["suggested_file"] != d.attachment_id:
            raise AtsError("Choose the source resume for this review record.")
        if d.candidate_id and action not in {"resume", "add", "talent", "next", "reject"}:
            raise AtsError("Save a new version separately for an existing candidate.")
        file = selected(item, d.attachment_id)
    versions = related_files(
        conn, engine, box, settings, row, item, d, cid, key, digest, paths, role
    )
    if file:
        versions.append(save_file(conn, engine, box, settings, row, file, cid, key, digest, paths))
    item["resume_ids"] = list(dict.fromkeys(versions))
    resume_id = versions[-1] if versions else None
    state = "SAVED_TO_DATABASE"
    if action in ("add", "reject"):
        state = "ADDED_TO_JD" if action == "add" else "REJECTED_FOR_JD"
        for jid in chosen:
            membership = None
            if action == "add":
                token = request_receipts.set_key(str(uuid5(key, f"pool:{jid}")))
                try:
                    membership = jobs.associate(conn, jid, cid)["id"]
                finally:
                    request_receipts.request_key.reset(token)
            outcomes.append(
                dict(job_id=jid, jd_code=active[jid], membership_id=membership, status=state)
            )
    return state, cid, resume_id, outcomes


def decide(engine, box, settings, aid, d, role, key: UUID):
    submitted = d.model_dump(mode="json")
    # Keep retry receipts from earlier Inbox versions valid.
    if not d.attachments:
        submitted.pop("attachments")
    if d.identity_choice is None:
        submitted.pop("identity_choice")
    fingerprint = request_receipts.digest("intake", [aid, role, submitted])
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
            if row["revision"] != d.revision or row["status"] not in PENDING:
                raise AtsError("This review changed or is complete. Reload before continuing.", 409)
            item = row["payload"]
            if item.get("completed"):
                raise AtsError("This application has already been completed.", 409)
            if "imported" not in item:
                item.update(box.metadata(row["gmail_id"]))
            original_keys = set(item["keys"])
            correct(item, d)
            comparison = matching.compare(
                conn, [dict(item, id=aid, candidate_id=row["candidate_id"])], mailbox_key=box.key
            )[0]
            state, cid, rid, outcomes = business(
                conn, engine, row, item, d, key, role, box, settings, paths, comparison
            )
            if d.action in {"hold", "draft"}:
                item["draft"] = dict(
                    job_id=d.job_id,
                    job_ids=d.job_ids,
                    resolution=d.resolution,
                    attachment_id=d.attachment_id,
                    attachments=[a.model_dump() for a in d.attachments],
                )
            else:
                item.pop("draft", None)
                item["completed"] = True
                item["job_ids"] = [j["job_id"] for j in outcomes]
                item["resume_id"] = rid or item.get("resume_id")
            result = dict(
                id=aid,
                revision=d.revision + 1,
                candidate_id=cid,
                status=state,
                resume_id=rid,
                resume_ids=item.get("resume_ids", []),
                jobs=outcomes,
            )
            suggestions = matching.top(item, matching.active(conn))
            jid = outcomes[0]["job_id"] if outcomes else None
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
                jobs=outcomes,
                previous_status=row["status"],
                imported=item.get("imported"),
                job_title=item["fields"].get("job_title"),
                gmail_id=row["gmail_id"],
                channel="Gmail Inbox",
                received=row["received"],
                applied_role=item["fields"].get("applied_role"),
                original_source=item["original"]["source"],
                job_id=jid,
                changes=d.changes,
                category=d.category,
                source=d.source,
                approved=d.approved,
                resolution=item.get("resolution", d.resolution),
                identity_choice=d.identity_choice,
                attachments=[a.model_dump() for a in d.attachments],
                resume_ids=item.get("resume_ids", []),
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
