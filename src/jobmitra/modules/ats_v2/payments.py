"""Exact-money, append-only placement ledgers. Never infer fees or move candidates."""

import hashlib
import json
import re
from datetime import date, timedelta
from decimal import Decimal
from typing import Literal
from uuid import NAMESPACE_URL, UUID, uuid4, uuid5

from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import text

from . import onboarding_store, request_receipts, unified
from .common import AtsError, one, utc_now
from .database import transaction

Payer = Literal["CANDIDATE", "COMPANY"]


def paise(value):
    if not isinstance(value, str) or not re.fullmatch(r"\d{1,12}(?:\.\d{1,2})?", value):
        raise ValueError("Use a positive rupee amount with at most two decimal places.")
    result = int(Decimal(value) * 100)
    if not 0 < result <= 10_000_000_000_000:
        raise ValueError("Amount is outside the supported range.")
    return result


class Terms(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    idempotency_key: UUID
    expected_revision: int = Field(ge=0)
    amount: str
    due_on: date | None = None
    terms: str = Field(min_length=1, max_length=3000)
    note: str = Field(default="", max_length=3000)
    confirmed: Literal[True]

    @field_validator("amount")
    @classmethod
    def exact(cls, value):
        paise(value)
        return value


class Receipt(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    idempotency_key: UUID
    expected_revision: int = Field(gt=0)
    amount: str
    payment_on: date
    payment_mode: Literal["UPI", "BANK_TRANSFER", "CASH", "CHEQUE", "OTHER", "NOT_SPECIFIED"] = (
        "NOT_SPECIFIED"
    )
    transaction_reference: str = Field(default="", max_length=100)
    note: str = Field(default="", max_length=3000)
    confirmed: Literal[True]

    @field_validator("amount")
    @classmethod
    def exact(cls, value):
        paise(value)
        return value


class Reverse(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    idempotency_key: UUID
    expected_revision: int = Field(gt=0)
    payment_on: date
    note: str = Field(min_length=5, max_length=3000)
    confirmed: Literal[True]


class Filters(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    search: str = Field(default="", max_length=200)
    status: Literal[
        "ALL", "SETUP_PENDING", "TERMS_UNCONFIRMED", "NOT_DUE", "DUE_SOON", "OVERDUE", "PAID"
    ] = "ALL"
    page: int = Field(default=1, ge=1, le=100000)
    page_size: int = Field(default=20, ge=10, le=100)
    job_id: int | None = Field(default=None, gt=0)

    @field_validator("page_size")
    @classmethod
    def supported_page_size(cls, value):
        if value not in {10, 20, 50, 100}:
            raise ValueError("Choose 10, 20, 50 or 100 records per page.")
        return value


def placement(conn, link_id):
    onboarding_store.require(conn)
    link = one(conn, "jd_candidates", link_id)
    if (
        link["selection_outcome"] != "JOINED_CONFIRMED"
        or not link["joined_on"]
        or not link["joining_confirmed_at_utc"]
    ):
        raise AtsError("Payment setup requires a confirmed placement.", 409)
    return link


def balance(conn, obligation_id):
    row = (
        conn.execute(
            text("SELECT * FROM v_payment_balances WHERE id=:id"), {"id": str(obligation_id)}
        )
        .mappings()
        .first()
    )
    if row is None:
        raise AtsError("Payment obligation not found.", 404)
    return dict(row)


def status(row, today):
    if row.get("amount_paise") is None:
        return "SETUP_PENDING"
    if row["outstanding_paise"] == 0:
        return "PAID"
    if not row.get("due_on"):
        return "TERMS_UNCONFIRMED"
    due = date.fromisoformat(row["due_on"])
    return (
        "OVERDUE" if due < today else "DUE_SOON" if due <= today + timedelta(days=7) else "NOT_DUE"
    )


def public(row, today=None):
    today = today or unified.office_today()
    result = {**row, "status": status(row, today)}
    for key in ["amount_paise", "received_paise", "outstanding_paise"]:
        if key in result:
            result[key] = str(result[key]) if result[key] is not None else None
    if row.get("joined_on"):
        joined = date.fromisoformat(row["joined_on"])
        warnings = []
        if row.get("due_on") and row["due_on"] < row["joined_on"]:
            warnings.append("Agreed due date predates joining; original terms preserved.")
        if row.get("first_payment_on") and row["first_payment_on"] < row["joined_on"]:
            warnings.append("Historical payment predates joining; original receipts preserved.")
        result["joining_date_conflicts"] = warnings
        result.update(
            days_since_joining=(today - joined).days,
            invoice_eligibility_on=(joined + timedelta(days=30)).isoformat(),
            invoice_status="Generation on hold",
        )
    return result


BASE = """SELECT l.id AS jd_candidate_id,l.candidate_id,l.job_id,l.joined_on,
 c.full_name AS candidate_name,j.title AS job_title,j.company_id,co.company_name,
 o.id AS obligation_id,b.revision,b.amount_paise,b.received_paise,b.outstanding_paise,
 b.due_on,b.terms,(SELECT min(t.payment_on) FROM payment_transactions t
 WHERE t.obligation_id=o.id) AS first_payment_on
 FROM jd_candidates l JOIN candidates c ON c.id=l.candidate_id
 JOIN job_descriptions j ON j.id=l.job_id JOIN companies co ON co.id=j.company_id
 LEFT JOIN payment_obligations o ON o.jd_candidate_id=l.id AND o.payer=:payer
 LEFT JOIN v_payment_balances b ON b.id=o.id
 WHERE l.selection_outcome='JOINED_CONFIRMED' AND l.joined_on IS NOT NULL
 AND l.joining_confirmed_at_utc IS NOT NULL"""


def listing(engine, payer, filters):
    today = unified.office_today()
    params = {
        "payer": payer,
        "today": today.isoformat(),
        "soon": (today + timedelta(days=7)).isoformat(),
        "limit": filters.page_size,
        "offset": (filters.page - 1) * filters.page_size,
    }
    query = BASE
    if filters.job_id:
        query += " AND l.job_id=:job"
        params["job"] = filters.job_id
    if filters.search:
        needle = filters.search.casefold().replace("!", "!!").replace("%", "!%").replace("_", "!_")
        params["q"] = "%" + needle + "%"
        query += (
            " AND (lower(c.full_name) LIKE :q ESCAPE '!' "
            "OR lower(j.title) LIKE :q ESCAPE '!' "
            "OR lower(co.company_name) LIKE :q ESCAPE '!')"
        )
    classified = (
        "SELECT rows.*,CASE WHEN amount_paise IS NULL THEN 'SETUP_PENDING' WHEN "
        "outstanding_paise=0 THEN 'PAID' WHEN due_on IS NULL THEN "
        "'TERMS_UNCONFIRMED' WHEN due_on<:today THEN 'OVERDUE' WHEN due_on<=:soon"
        " THEN 'DUE_SOON' ELSE 'NOT_DUE' END AS status FROM (" + query + ") rows"
    )
    filtered = "SELECT * FROM (" + classified + ") results WHERE (:status='ALL' OR status=:status)"
    params["status"] = filters.status
    with engine.connect() as conn:
        onboarding_store.require(conn)
        total = conn.scalar(text("SELECT count(*) FROM (" + filtered + ") matching"), params)
        rows = (
            conn.execute(
                text(
                    filtered
                    + " ORDER BY joined_on DESC,jd_candidate_id DESC LIMIT :limit OFFSET :offset"
                ),
                params,
            )
            .mappings()
            .all()
        )
        invoice_notes = {}
        if payer == "COMPANY" and rows:
            ids = {
                "j" + str(i): value for i, value in enumerate(sorted({r["job_id"] for r in rows}))
            }
            notes = conn.execute(
                text(
                    "SELECT candidate_id,job_id,details_json,notes FROM candidate_activities "
                    "WHERE status<>'CANCELLED' AND job_id IN ("
                    + ",".join(":" + k for k in ids)
                    + ") "
                    "AND json_extract(details_json,'$.kind')='PLACEMENT_MILESTONE' "
                    "AND json_extract(details_json,'$.milestone')='invoice' ORDER BY id DESC"
                ),
                ids,
            ).mappings()
            for note in notes:
                key = (note["job_id"], note["candidate_id"])
                if key not in invoice_notes:
                    value = json.loads(note["details_json"]).get("value")
                    invoice_notes[key] = "Manual historical status: " + str(value)
    items = [public(dict(r), today) for r in rows]
    for item in items:
        if (item["job_id"], item["candidate_id"]) in invoice_notes:
            item["invoice_status"] = (
                invoice_notes[(item["job_id"], item["candidate_id"])] + " · Generation on hold"
            )
    return {
        "items": items,
        "total": total,
        "page": filters.page,
        "page_size": filters.page_size,
        "today": today.isoformat(),
        "payer": payer,
    }


def audit(conn, link, kind, actor, payload):
    conn.execute(
        text(
            "INSERT INTO "
            "recruitment_events(candidate_id,job_id,jd_candidate_id,event_type,payload_json)"
            " VALUES(:c,:j,:l,:kind,:data)"
        ),
        {
            "c": link["candidate_id"],
            "j": link["job_id"],
            "l": link["id"],
            "kind": kind,
            "data": json.dumps({"actor_context": actor, **payload}),
        },
    )


def insert(conn, table, row):
    # Caller selects one literal table, never request input.
    if table not in {"payment_obligations", "payment_terms", "payment_transactions"}:
        raise ValueError("Unsupported ledger table")
    conn.execute(
        text(
            "INSERT INTO "
            + table
            + "("
            + ",".join(row)
            + ") VALUES("
            + ",".join(":" + k for k in row)
            + ")"
        ),
        row,
    )


def base_row(data, scope, payload, role):
    return {
        "id": str(uuid4()),
        "created_at": utc_now(),
        "actor_context": role,
        "request_key": str(data.idempotency_key),
        "request_hash": request_receipts.digest(scope, payload),
    }


def configure(engine, link_id, payer, data, role):
    scope = "payment-terms"
    payload = {"membership": link_id, "payer": payer, **data.model_dump(mode="json")}
    with transaction(engine) as conn:
        link = placement(conn, link_id)
        prior = request_receipts.replay(conn, scope, payload)
        if prior:
            return public(balance(conn, prior))
        obligation = conn.scalar(
            text("SELECT id FROM payment_obligations WHERE jd_candidate_id=:l AND payer=:p"),
            {"l": link_id, "p": payer},
        )
        before = balance(conn, obligation) if obligation else None
        if (before["revision"] or 0 if before else 0) != data.expected_revision:
            raise AtsError("Payment terms changed. Reload before confirming.", 409)
        if data.expected_revision and not data.note:
            raise AtsError("Explain the payment terms correction.")
        amount = paise(data.amount)
        if before and amount < before["received_paise"]:
            raise AtsError("Confirmed amount cannot erase received payments.", 409)
        if data.due_on and data.due_on < date.fromisoformat(link["joined_on"]):
            raise AtsError("Payment due date cannot precede actual joining.")
        if obligation is None:
            row = {
                **base_row(data, "payment-obligation", payload, role),
                "jd_candidate_id": link_id,
                "payer": payer,
            }
            obligation = row["id"]
            insert(conn, "payment_obligations", row)
        insert(
            conn,
            "payment_terms",
            {
                **base_row(data, scope, payload, role),
                "obligation_id": obligation,
                "revision": data.expected_revision + 1,
                "amount_paise": amount,
                "due_on": data.due_on.isoformat() if data.due_on else None,
                "terms": data.terms,
                "note": data.note,
            },
        )
        result = balance(conn, obligation)
        audit(
            conn,
            link,
            "PAYMENT_TERMS_CONFIRMED",
            role,
            {
                "obligation_id": obligation,
                "payer": payer,
                "revision": result["revision"],
                "amount_paise": str(amount),
                "status": status(result, unified.office_today()),
            },
        )
        request_receipts.record(
            conn,
            scope,
            payload,
            obligation,
            candidate_id=link["candidate_id"],
            job_id=link["job_id"],
        )
    return public(result)


def record_payment(engine, obligation_id, data, role, *, reverse_id=None):
    scope = "payment-reversal" if reverse_id else "payment-receipt"
    payload = {
        "obligation": str(obligation_id),
        "reverse": str(reverse_id) if reverse_id else None,
        **data.model_dump(mode="json"),
    }
    with transaction(engine) as conn:
        onboarding_store.require(conn)
        obligation = (
            conn.execute(
                text("SELECT * FROM payment_obligations WHERE id=:id"), {"id": str(obligation_id)}
            )
            .mappings()
            .first()
        )
        if not obligation:
            raise AtsError("Payment obligation not found.", 404)
        link = one(conn, "jd_candidates", obligation["jd_candidate_id"])
        prior = request_receipts.replay(conn, scope, payload)
        if prior:
            return public(balance(conn, obligation_id))
        before = balance(conn, obligation_id)
        if before["revision"] != data.expected_revision:
            raise AtsError("Payment terms changed. Reload before recording.", 409)
        if not date.fromisoformat(link["joined_on"]) <= data.payment_on <= unified.office_today():
            raise AtsError("Use a payment date between actual joining and today.")
        if reverse_id:
            original = (
                conn.execute(
                    text(
                        "SELECT * FROM payment_transactions WHERE id=:id "
                        "AND obligation_id=:o AND kind='PAYMENT'"
                    ),
                    {"id": str(reverse_id), "o": str(obligation_id)},
                )
                .mappings()
                .first()
            )
            if not original:
                raise AtsError("Choose an original payment in this obligation.", 404)
            if data.payment_on < date.fromisoformat(original["payment_on"]):
                raise AtsError("Correction date cannot precede the original payment.")
            if conn.scalar(
                text("SELECT count(*) FROM payment_transactions WHERE reverses_id=:id"),
                {"id": str(reverse_id)},
            ):
                raise AtsError("This payment already has an immutable reversal.", 409)
            amount = original["amount_paise"]
            mode = original["payment_mode"]
            reference = ""
        else:
            amount = paise(data.amount)
            mode = data.payment_mode
            reference = data.transaction_reference
            if amount > before["outstanding_paise"]:
                raise AtsError("Payment exceeds the outstanding balance.", 409)
            if reference and conn.scalar(
                text(
                    "SELECT count(*) FROM payment_transactions WHERE obligation_id=:o AND "
                    "kind='PAYMENT' AND reference_key=:r"
                ),
                {"o": str(obligation_id), "r": reference.strip().lower()},
            ):
                raise AtsError("This transaction reference was already recorded.", 409)
        row = {
            **base_row(data, scope, payload, role),
            "obligation_id": str(obligation_id),
            "kind": "REVERSAL" if reverse_id else "PAYMENT",
            "amount_paise": amount,
            "payment_on": data.payment_on.isoformat(),
            "payment_mode": mode,
            "transaction_reference": reference,
            "reference_key": reference.strip().lower(),
            "note": data.note,
            "reverses_id": str(reverse_id) if reverse_id else None,
        }
        insert(conn, "payment_transactions", row)
        result = balance(conn, obligation_id)
        audit(
            conn,
            link,
            "PAYMENT_REVERSED" if reverse_id else "PAYMENT_RECORDED",
            role,
            {
                "obligation_id": str(obligation_id),
                "payer": obligation["payer"],
                "transaction_id": row["id"],
                "amount_paise": str(amount),
                "status": status(result, unified.office_today()),
            },
        )
        request_receipts.record(
            conn,
            scope,
            payload,
            str(obligation_id),
            candidate_id=link["candidate_id"],
            job_id=link["job_id"],
        )
    return public(result)


def history(engine, obligation_id):
    with engine.connect() as conn:
        onboarding_store.require(conn)
        state = balance(conn, obligation_id)
        terms = (
            conn.execute(
                text("SELECT * FROM payment_terms WHERE obligation_id=:id ORDER BY revision DESC"),
                {"id": str(obligation_id)},
            )
            .mappings()
            .all()
        )
        receipts = (
            conn.execute(
                text(
                    "SELECT * FROM payment_transactions WHERE obligation_id=:id "
                    "ORDER BY created_at,id"
                ),
                {"id": str(obligation_id)},
            )
            .mappings()
            .all()
        )

        def safe(row):
            return {
                k: str(v) if k == "amount_paise" else v
                for k, v in row.items()
                if k not in {"request_key", "request_hash"}
            }

        return {
            "balance": public(state),
            "terms": [safe(r) for r in terms],
            "transactions": [safe(r) for r in receipts],
        }


def ensure_accounts(conn, link, role):
    """Called inside the joining/backfill transaction; no amounts or receipts invented."""
    if not onboarding_store.installed(conn):
        return 0  # Pre-extension joining remains compatible; ledger APIs report migration required.
    if (
        link["selection_outcome"] != "JOINED_CONFIRMED"
        or not link["joined_on"]
        or not link["joining_confirmed_at_utc"]
    ):
        raise AtsError("Payment accounts require a confirmed placement.", 409)
    created = 0
    for payer in ("CANDIDATE", "COMPANY"):
        payload = {
            "jd_candidate_id": link["id"],
            "candidate_id": link["candidate_id"],
            "job_id": link["job_id"],
            "joined_on": link["joined_on"],
            "payer": payer,
        }
        key = str(
            uuid5(
                NAMESPACE_URL, "jobmitra:placement-payment-account:" + str(link["id"]) + ":" + payer
            )
        )
        result = conn.execute(
            text(
                "INSERT INTO payment_obligations(id,jd_candidate_id,payer,created_at,actor_context,"
                "request_key,request_hash) VALUES(:id,:link,:payer,:at,:actor,:key,:hash) "
                "ON CONFLICT(jd_candidate_id,payer) DO NOTHING"
            ),
            {
                "id": key,
                "link": link["id"],
                "payer": payer,
                "at": utc_now(),
                "actor": role,
                "key": key,
                "hash": request_receipts.digest("placement-payment-account", payload),
            },
        )
        if result.rowcount:
            created += 1
            audit(
                conn,
                link,
                "PAYMENT_ACCOUNT_OPENED",
                role,
                {**payload, "obligation_id": key, "amount_confirmed": False},
            )
    return created


def account_plan(conn):
    installed = onboarding_store.installed(conn)
    joined = (
        conn.execute(
            text(
                "SELECT l.id,l.candidate_id,l.job_id,j.company_id,l.joined_on "
                "FROM jd_candidates l JOIN job_descriptions j ON j.id=l.job_id "
                "WHERE l.selection_outcome='JOINED_CONFIRMED' AND l.joined_on IS NOT NULL "
                "AND l.joining_confirmed_at_utc IS NOT NULL ORDER BY l.id"
            )
        )
        .mappings()
        .all()
    )
    existing = (
        set(conn.execute(text("SELECT jd_candidate_id,payer FROM payment_obligations")).all())
        if installed
        else set()
    )
    missing = [
        {**dict(row), "payer": payer}
        for row in joined
        for payer in ("CANDIDATE", "COMPANY")
        if (row["id"], payer) not in existing
    ]
    return {
        "migration_required": not installed,
        "confirmed_placements": len(joined),
        "missing_accounts": len(missing),
        "items": missing,
    }


def _business_fingerprints(conn, last_event):
    from .database import CORE_TABLES

    result = {}
    for name in sorted(CORE_TABLES):
        rows = conn.execute(
            text(
                "SELECT * FROM "
                + name
                + (" WHERE id<=:last" if name == "recruitment_events" else "")
            ),
            {"last": last_event},
        ).mappings()
        values = sorted(json.dumps(dict(row), sort_keys=True, default=str) for row in rows)
        result[name] = {
            "count": len(values),
            "sha256": hashlib.sha256(json.dumps(values).encode()).hexdigest(),
        }
    return result


def reconcile_accounts(engine, role, *, apply=False):
    if not apply:
        with engine.connect() as conn:
            return account_plan(conn)
    with transaction(engine) as conn:
        onboarding_store.require(conn)
        last = conn.scalar(text("SELECT coalesce(max(id),0) FROM recruitment_events"))
        before = _business_fingerprints(conn, last)
        plan = account_plan(conn)
        created = 0
        for link_id in sorted({row["id"] for row in plan["items"]}):
            created += ensure_accounts(conn, one(conn, "jd_candidates", link_id), role)
        after = _business_fingerprints(conn, last)
        if before != after:
            raise RuntimeError("Reconciliation changed an existing business record; rolled back.")
        remaining = account_plan(conn)
        if remaining["missing_accounts"]:
            raise RuntimeError("Payment account reconciliation incomplete; rolled back.")
        return {
            "created_accounts": created,
            "skipped_accounts": plan["confirmed_placements"] * 2 - created,
            "original_business_records_preserved": True,
            "remaining_missing": 0,
        }
