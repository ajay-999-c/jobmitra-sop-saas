"""Intake-only state. The original SQLite database is opened read-only."""

import json
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import text

from ..common import AtsError
from ..database import transaction
from . import extraction, matching

PENDING = "PENDING_REVIEW"
FAILED = "PROCESSING_FAILED"
DUP = "DUPLICATE_REVIEW"


def JSON(data):
    return json.dumps(data, ensure_ascii=False, default=str)


def get(conn, box, aid, lock=False):
    row = (
        conn.execute(
            text(
                "SELECT * FROM candidate_intake WHERE mailbox_key=:key AND id=:id"
                + (" FOR UPDATE" if lock else "")
            ),
            {"key": box.key, "id": aid},
        )
        .mappings()
        .first()
    )
    if not row:
        raise AtsError("Application not found.", 404)
    if getattr(box, "restricted", False):
        from .permissions import visible

        if not visible(row):
            raise AtsError("Application not found.", 404)
    return dict(row)


def header(m):
    return {
        k: (m.get(k) or "").replace("\x00", "")
        for k in ("subject", "sender", "sender_name", "extensions")
    }


def index(engine, box, after, *, repair=False):
    """Project headers only. Backfill existing queue rows without changing review state."""
    if not after and not repair:
        with engine.connect() as conn:
            after = conn.scalar(
                text("""SELECT COALESCE(min(local_id) FILTER
                (WHERE NOT (payload ? 'header'))-1,max(local_id),0)
                FROM candidate_intake WHERE mailbox_key=:key"""),
                {"key": box.key},
            )
    rows = box.headers(after, 101)
    if rows:
        batch = []
        for m in rows[:100]:
            payload = dict(
                header=header(m),
                source="Unknown",
                category="UNCLASSIFIED",
                fields={},
                files=[],
                suggested_file=None,
                signals=[],
                corrections={},
                keys=[],
                evidence={},
                received=m["received"],
                context="",
                multiple=False,
            )
            batch.append(dict(mid=m["gmail_id"], lid=m["id"], ts=m["received"], p=payload))
        with transaction(engine) as conn:
            params = {"k": box.key, "batch": JSON(batch)}
            conn.execute(
                text("""INSERT INTO candidate_intake(mailbox_key,gmail_id,local_id,
              slot,received,status,duplicate,payload,suggestions)
              SELECT :k,b.mid,b.lid,0,b.ts,'IMPORTED','NEW_CANDIDATE',b.p,'[]'
              FROM jsonb_to_recordset(CAST(:batch AS jsonb))
              AS b(mid text,lid bigint,ts bigint,p jsonb)
              ON CONFLICT(mailbox_key,gmail_id,slot) DO NOTHING"""),
                params,
            )
            conn.execute(
                text("""UPDATE candidate_intake AS i SET payload=jsonb_set(i.payload,
             '{header}',b.p->'header') FROM jsonb_to_recordset(CAST(:batch AS jsonb))
             AS b(mid text,p jsonb) WHERE i.mailbox_key=:k AND i.gmail_id=b.mid
             AND NOT (i.payload ? 'header')"""),
                params,
            )
    return dict(after=rows[min(99, len(rows) - 1)]["id"] if rows else after, more=len(rows) > 100)


def contacts(conn):
    return {
        e.lower()
        for (row,) in conn.execute(text("SELECT contacts_json FROM companies"))
        for e in extraction.paste_headers.EMAIL.findall(row)
    }


def ingest(engine, box, limit, retry=None, revision=None):
    with engine.connect() as conn:
        known = contacts(conn)
        if retry:
            app = get(conn, box, retry)
            if app["status"] != FAILED or app["revision"] != revision:
                raise AtsError("This item changed. Reload the queue.", 409)
            rows = [dict(id=app["local_id"], gmail_id=app["gmail_id"], received=app["received"])]
        else:
            cursor = conn.scalar(
                text("SELECT max(local_id) FROM candidate_intake WHERE mailbox_key=:k"),
                {"k": box.key},
            )
            waiting = (
                conn.execute(
                    text("""SELECT id AS aid,local_id AS id,gmail_id,received,
                payload->'header' AS header FROM candidate_intake
                WHERE mailbox_key=:k AND status='IMPORTED' ORDER BY local_id LIMIT 11"""),
                    {"k": box.key},
                )
                .mappings()
                .all()
            )
            rows = [dict(r) for r in waiting]
            rows.extend(box.pending(cursor or 0, 11 - len(rows)))
    parsed = []
    inserted = failed = 0
    # Parsing happens outside the ATS writer lock. A record is committed only
    # after every review slot belonging to its original message has been saved.
    for row in rows[:10]:
        try:
            m = box.message(row["gmail_id"])
            items = list(extraction.applications(box, m, known, limit))
            for item in items:
                item["header"] = dict(
                    header(m), extensions=",".join(f["extension"] or "" for f in m["files"])
                )
        except Exception:
            items = [
                dict(
                    category="UNCLASSIFIED",
                    source="Unknown",
                    signals=["Source processing failed"],
                    fields={},
                    evidence={},
                    corrections={},
                    context="",
                    files=[],
                    suggested_file=None,
                    multiple=False,
                    received=row["received"],
                    failed=True,
                    header=row.get("header", {}),
                )
            ]
        parsed.append((row, items))
    if not parsed:
        return dict(processed=0, failed=0, more=False)
    with transaction(engine) as conn:
        if retry:
            locked = get(conn, box, retry, True)
            if locked["revision"] != revision or locked["status"] != FAILED:
                raise AtsError("Application changed. Reload the queue.", 409)
        jds = matching.active(conn)
        current = []
        for row, items in parsed:
            for slot, item in enumerate(items):
                item["keys"] = list(matching.identities(item))
                args = dict(
                    key=box.key,
                    mid=row["gmail_id"],
                    lid=row["id"],
                    slot=slot,
                    received=row["received"],
                    payload=JSON(item),
                    suggestions=JSON(matching.top(item, jds)),
                )
                if row.get("aid") and not slot:
                    aid = conn.scalar(
                        text("""UPDATE candidate_intake SET payload=CAST(:payload AS jsonb),
                        suggestions=CAST(:suggestions AS jsonb),revision=revision+1
                        WHERE id=:id AND status='IMPORTED' RETURNING id"""),
                        {**args, "id": row["aid"]},
                    )
                elif retry and not slot:
                    aid = retry
                    conn.execute(
                        text("""UPDATE candidate_intake SET payload=CAST(:payload AS jsonb),
                        suggestions=CAST(:suggestions AS jsonb),revision=revision+1
                        WHERE id=:id"""),
                        {**args, "id": aid},
                    )
                else:
                    aid = conn.scalar(
                        text("""INSERT INTO candidate_intake(mailbox_key,gmail_id,local_id,
                        slot,received,status,duplicate,payload,suggestions) VALUES
                        (:key,:mid,:lid,:slot,:received,'IMPORTED','NEW_CANDIDATE',
                        CAST(:payload AS jsonb),CAST(:suggestions AS jsonb))
                        ON CONFLICT(mailbox_key,gmail_id,slot) DO NOTHING RETURNING id"""),
                        args,
                    )
                if aid:
                    current.append(dict(item, id=aid))
        if current:
            refresh(conn, box, current)
            refresh_related(
                conn, box, {k for r in current for k in r["keys"]}, {r["id"] for r in current}
            )
            inserted += len(current)
            failed += sum(bool(i.get("failed")) for i in current)
    return dict(processed=inserted, failed=failed, more=len(rows) > 10)


def refresh(conn, box, items):
    decisions = matching.compare(conn, items, mailbox_key=box.key)
    updates = []
    for item, comparison in zip(items, decisions, strict=True):
        duplicate = comparison["status"]
        status = FAILED if item.get("failed") else PENDING if duplicate == "NEW_CANDIDATE" else DUP
        if item.get("status") == "ON_HOLD":
            status = "ON_HOLD"
        updates.append(dict(id=item["id"], duplicate=duplicate, status=status))
    conn.execute(
        text("UPDATE candidate_intake SET duplicate=:duplicate,status=:status WHERE id=:id"),
        updates,
    )


def refresh_related(conn, box, keys, exclude):
    """Refresh related queue indicators without replacing draft fields or decisions."""
    if not keys:
        return
    cursor = 0
    while True:
        rows = (
            conn.execute(
                text("""SELECT id,payload,status FROM candidate_intake
            WHERE mailbox_key=:box AND id>:cursor AND payload->'keys' ?| CAST(:keys AS text[])
            AND status IN ('PENDING_REVIEW','DUPLICATE_REVIEW','ON_HOLD')
            ORDER BY id LIMIT 25"""),
                {"box": box.key, "cursor": cursor, "keys": list(keys)},
            )
            .mappings()
            .all()
        )
        if not rows:
            break
        related = [
            dict(r["payload"], id=r["id"], status=r["status"])
            for r in rows
            if r["id"] not in exclude
        ]
        if related:
            refresh(conn, box, related)
        if len(rows) < 25:
            break
        cursor = rows[-1]["id"]


def browse(conn, box, filters):
    params = {"key": box.key}
    candidate = """(payload->>'category' IN ('DIRECT_APPLICATION','JOB_PORTAL_APPLICATION',
        'RESUME_UPDATE','CANDIDATE_FOLLOW_UP') AND status<>'NOT_A_CANDIDATE')"""
    tabs = {
        "total": "TRUE",
        "all": "TRUE",
        "rejected": "status IN ('REJECTED_FOR_JD','NOT_A_CANDIDATE')",
        "others": "NOT " + candidate + " AND status<>'NOT_A_CANDIDATE'",
        "applications": candidate,
        "new": candidate + " AND duplicate='NEW_CANDIDATE'",
        "existing": candidate + " AND duplicate='EXISTING_CANDIDATE'",
        "possible": candidate + " AND duplicate IN ('POSSIBLE_DUPLICATE','CONFLICTING_IDENTITY')",
        "pending": candidate + " AND status IN ('PENDING_REVIEW','DUPLICATE_REVIEW','ON_HOLD')",
        "processed": "status IN ('ADDED_TO_JD','SAVED_TO_DATABASE',"
        "'REJECTED_FOR_JD','NOT_A_CANDIDATE')",
        "held": "status='ON_HOLD'",
        "company": "payload->>'category'='COMPANY_COMMUNICATION'",
        "promotional": "payload->>'category'='PROMOTIONAL'",
        "unclassified": "payload->>'category'='UNCLASSIFIED' AND status<>'IMPORTED'",
        "waiting": "status='IMPORTED'",
        "failed": "status='PROCESSING_FAILED'",
        "added": "status='ADDED_TO_JD'",
    }
    clauses = ["mailbox_key=:key"]
    if getattr(box, "restricted", False):
        clauses.extend([candidate, "payload->>'released'='true'"])
    for name, column in {
        "name": "payload->'fields'->>'full_name'",
        "email": "concat(payload->'fields'->>'email',' ',payload->'header'->>'sender')",
        "subject": "payload->'header'->>'subject'",
        "sender": "concat(payload->'header'->>'sender_name',' ',payload->'header'->>'sender')",
        "q": """concat_ws(' ',payload->'fields'->>'full_name',payload->'fields'->>'email',
            payload->'header'->>'subject',payload->'header'->>'sender_name',
            payload->'header'->>'sender',payload->'fields'->>'applied_role')""",
        "status": "status",
        "duplicate": "duplicate",
        "source": "payload->>'source'",
        "reviewer": "reviewer",
        "role": "payload->'fields'->>'applied_role'",
        "location": "concat(payload->'fields'->>'current_city',' ',"
        "payload->'fields'->>'preferred_cities')",
    }.items():
        if value := filters.get(name):
            op = "=" if name in {"status", "duplicate", "source"} else "ILIKE"
            clauses.append(f"({column}) {op} :{name}")
            params[name] = value if op == "=" else "%" + value + "%"
    for name, op in (("from_date", ">="), ("to_date", "<")):
        if value := filters.get(name):
            try:
                day = date.fromisoformat(value) + timedelta(days=int(name == "to_date"))
                params[name] = int(
                    datetime.combine(day, time(), ZoneInfo("Asia/Kolkata")).timestamp() * 1000
                )
            except (ValueError, OverflowError):
                raise AtsError("Check the received date range.") from None
            clauses.append(f"received {op} :{name}")
    for name, op in (("min_years", ">="), ("max_years", "<=")):
        if value := filters.get(name):
            try:
                params[name] = float(value)
            except ValueError:
                raise AtsError("Enter experience in years.") from None
            clauses.append(f"CAST(payload->'fields'->>'experience_years' AS float) {op} :{name}")
    if "from_date" in params and "to_date" in params and params["from_date"] >= params["to_date"]:
        raise AtsError("Check the received date range.")
    if value := filters.get("resume"):
        clauses.append(
            "payload->>'suggested_file' IS " + ("NOT " if value == "yes" else "") + "NULL"
        )
    if jd := filters.get("jd"):
        clauses.append("""EXISTS (SELECT 1 FROM jsonb_array_elements(suggestions) AS s
            WHERE concat(s->>'jd_code',' ',s->>'title',' ',s->>'company_name') ILIKE :jd)""")
        params["jd"] = "%" + jd + "%"
    if value := filters.get("body"):
        if getattr(box, "restricted", False):
            raise AtsError("Mailbox permission required.", 403)
        clauses.append("local_id=ANY(:local_ids)")
        params["local_ids"] = box.body_matches(value)
    if value := filters.get("attachment"):
        column = "COALESCE(payload->'header'->>'extensions','')"
        if value in {"yes", "no"}:
            clauses.append(column + ("<>''" if value == "yes" else "=''"))
        else:
            clauses.append(":ext=ANY(string_to_array(" + column + ",','))")
            params["ext"] = value
    if filters.get("source") == "Other Job Portals":
        clauses.remove("(payload->>'source') = :source")
        clauses.append("payload->>'source' IN ('Other Job Portals','Apna')")
        params.pop("source")
    if kind := filters.get("kind"):
        if kind not in tabs:
            raise AtsError("Unknown inbox filter.")
        clauses.append(tabs[kind])
    # One message may generate multiple application rows (separate resumes).
    sums = ", ".join(
        ("count(DISTINCT gmail_id)" if name == "total" else "count(*)")
        + f" FILTER (WHERE {expr}) AS {name}"
        for name, expr in tabs.items()
    )
    summary = dict(
        conn.execute(
            text("SELECT " + sums + " FROM candidate_intake WHERE " + " AND ".join(clauses)), params
        )
        .mappings()
        .one()
    )
    clauses.append(tabs.get(filters.get("tab"), "TRUE"))
    where = " AND ".join(clauses)
    tab = filters.get("tab")
    total = summary.get(tab, summary["all"]) if tab != "total" else summary["all"]
    # Find the next pending application across page boundaries without loading
    # intermediate pages. Order wraps once, within the same filtered result.
    page = filters["page"]
    next_id = None
    if filters.get("advance"):
        try:
            received, aid = map(int, filters["advance"].split(","))
        except ValueError:
            raise AtsError("Check the review cursor.") from None
        cursor = conn.execute(
            text(
                "SELECT id,received FROM candidate_intake WHERE "
                + where
                + " AND "
                + tabs["pending"]
                + " ORDER BY ((received,id) < (:received,:id)) DESC,received DESC,id DESC LIMIT 1"
            ),
            {**params, "received": received, "id": aid},
        ).first()
        if cursor:
            next_id = cursor.id
            offset = conn.scalar(
                text(
                    "SELECT count(*) FROM candidate_intake WHERE "
                    + where
                    + " AND (received,id) > (:received,:id)"
                ),
                {**params, "received": cursor.received, "id": next_id},
            )
            page = offset // 25 + 1
    page = min(page, max(1, (total + 24) // 25))
    rows = conn.execute(
        text(
            """SELECT id,received,status,reviewer,duplicate,revision,
        payload->'header' AS header,
        payload->>'source' AS source,payload->>'category' AS category,
        jsonb_build_object('full_name',payload->'fields'->'full_name',
        'current_city',payload->'fields'->'current_city',
        'applied_role',payload->'fields'->'applied_role') AS fields,
        payload->>'suggested_file' AS resume,
        COALESCE(jsonb_array_length(payload->'job_ids'),CASE WHEN job_id IS NULL THEN 0 ELSE 1 END)
        AS job_count FROM candidate_intake WHERE """
            + where
            + " ORDER BY received DESC,id DESC LIMIT 25 OFFSET :offset"
        ),
        {**params, "offset": (page - 1) * 25},
    )
    items = [dict(r) for r in rows.mappings()]
    return dict(total=total, summary=summary, items=items, page=page, next_id=next_id)
