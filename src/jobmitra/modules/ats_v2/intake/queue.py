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
    return dict(row)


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
            rows = box.pending(cursor or 0, 11)
    parsed = []
    inserted = failed = 0
    # Parsing happens outside the ATS writer lock. A record is committed only
    # after every review slot belonging to its original message has been saved.
    for row in rows[:10]:
        try:
            m = box.message(row["gmail_id"])
            items = list(extraction.applications(box, m, known, limit))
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
                if retry and not slot:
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
    summary = dict(
        conn.execute(
            text("""SELECT count(*) AS total,
        count(*) FILTER (WHERE duplicate='NEW_CANDIDATE' AND status NOT IN
          ('PROCESSING_FAILED','NOT_A_CANDIDATE') AND payload->>'category' IN
          ('DIRECT_APPLICATION','JOB_PORTAL_APPLICATION','RESUME_UPDATE',
           'CANDIDATE_FOLLOW_UP')) AS new,
        count(*) FILTER (WHERE duplicate='EXISTING_CANDIDATE') AS existing,
        count(*) FILTER (WHERE duplicate IN ('POSSIBLE_DUPLICATE',
          'CONFLICTING_IDENTITY')) AS possible,
        count(*) FILTER (WHERE status IN ('PENDING_REVIEW','DUPLICATE_REVIEW')) AS pending,
        count(*) FILTER (WHERE status='ADDED_TO_JD') AS added,
        count(*) FILTER (WHERE status='ON_HOLD') AS held,
        count(*) FILTER (WHERE status='PROCESSING_FAILED') AS failed
        FROM candidate_intake WHERE mailbox_key=:key"""),
            params,
        )
        .mappings()
        .one()
    )
    clauses = ["mailbox_key=:key"]
    for name, column in {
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
    if value := filters.get("resume"):
        clauses.append(
            "payload->>'suggested_file' IS " + ("NOT " if value == "yes" else "") + "NULL"
        )
    if jd := filters.get("jd"):
        clauses.append("""EXISTS (SELECT 1 FROM jsonb_array_elements(suggestions) AS s
            WHERE concat(s->>'jd_code',' ',s->>'title',' ',s->>'company_name') ILIKE :jd)""")
        params["jd"] = "%" + jd + "%"
    where = " AND ".join(clauses)
    total = conn.scalar(text("SELECT count(*) FROM candidate_intake WHERE " + where), params)
    rows = conn.execute(
        text(
            """SELECT id,received,status,reviewer,duplicate,revision,
        payload->>'source' AS source,payload->>'category' AS category,
        payload->'fields' AS fields,payload->>'suggested_file' AS resume,
        payload->'files' AS files,payload->'suggested_file' AS suggested_file,
        payload->>'context' AS context FROM candidate_intake WHERE """
            + where
            + " ORDER BY received DESC,id DESC LIMIT 25 OFFSET :offset"
        ),
        {**params, "offset": (filters["page"] - 1) * 25},
    )
    items = [dict(r) for r in rows.mappings()]
    jds = matching.active(conn)
    pending = [r for r in items if r["status"] in {PENDING, DUP, "ON_HOLD"}]
    if pending:
        checks = matching.compare(conn, pending, mailbox_key=box.key)
        for item, check in zip(pending, checks, strict=True):
            item["duplicate"] = check["status"]
    for item in items:
        item.pop("files")
        item.pop("suggested_file")
        top = matching.top(item, jds)
        item["best"] = top[0] if top else None
        del item["context"]
    return dict(total=total, summary=summary, items=items)
