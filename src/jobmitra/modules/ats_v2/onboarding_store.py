"""Explicit additive extension. Installation is never called by app startup."""

import hashlib
import sqlite3
from functools import lru_cache
from pathlib import Path

from sqlalchemy import text

from .common import AtsError
from .database import has_table

FILES = ("onboarding_v1_tables.sql", "onboarding_v1_postgres.sql", "onboarding_v1_sqlite.sql")
TABLES = frozenset(
    {
        "onboarding_versions",
        "payment_obligations",
        "payment_terms",
        "payment_transactions",
        "onboarding_offer_documents",
        "onboarding_document_actions",
    }
)
CHECKS = {
    ("payment_obligations", "onboarding_obligation_check"),
    ("payment_terms", "onboarding_terms_check"),
    ("payment_transactions", "onboarding_payment_check"),
    ("onboarding_offer_documents", "onboarding_offer_check"),
}


def source(name):
    return Path(__file__).with_name(name).read_bytes().replace(b"\r\n", b"\n")


def digest():
    return hashlib.sha256(b"\0".join(source(name) for name in FILES)).hexdigest()


def installed(conn):
    return has_table(conn, "onboarding_versions")


def require(conn):
    if not installed(conn):
        raise AtsError(
            "The reviewed onboarding/payment migration is required. "
            "No automatic migration was run.",
            503,
        )


def validate(conn):
    if conn.execute(text("SELECT version,definition_sha256 FROM onboarding_versions")).all() != [
        (1, digest())
    ]:
        raise RuntimeError("Onboarding/payment extension manifest mismatch.")
    if any(not has_table(conn, table) for table in TABLES):
        raise RuntimeError("Onboarding/payment extension table inventory mismatch.")


def postgres_triggers():
    return (
        CHECKS
        | {(t, "onboarding_immutable") for t in TABLES}
        | {(t, "onboarding_no_truncate") for t in TABLES}
    )


def apply_postgres(conn, schema):
    """psycopg connection; caller owns the sole transaction, backup and approval."""
    from .postgres import checked_schema

    checked_schema(schema)
    if conn.info.transaction_status.name != "INTRANS":
        raise RuntimeError("An explicit caller-owned transaction is required.")
    exists = conn.execute("SELECT to_regclass(%s)", (schema + ".onboarding_versions",)).fetchone()[
        0
    ]
    if exists:
        rows = conn.execute(
            f'SELECT version,definition_sha256 FROM "{schema}".onboarding_versions'
        ).fetchall()
        if rows != [(1, digest())]:
            raise RuntimeError("Onboarding/payment extension manifest mismatch.")
        return
    for name in FILES[:2]:
        conn.execute(source(name).decode("utf-8").replace("__V12_SCHEMA__", schema), prepare=False)
    for table in sorted(TABLES):
        for trigger, operation, scope in [
            ("onboarding_immutable", "UPDATE OR DELETE", "ROW"),
            ("onboarding_no_truncate", "TRUNCATE", "STATEMENT"),
        ]:
            conn.execute(
                f'CREATE TRIGGER {trigger} BEFORE {operation} ON "{schema}".{table} '
                f'FOR EACH {scope} EXECUTE FUNCTION "{schema}".onboarding_no_change()'
            )
    conn.execute(f'INSERT INTO "{schema}".onboarding_versions VALUES(1,%s)', (digest(),))


def sqlite_sql():
    body = source(FILES[0]).decode("utf-8").replace("__V12_SCHEMA__.", "") + source(
        FILES[2]
    ).decode("utf-8")
    for table in sorted(TABLES):
        for action in ("UPDATE", "DELETE"):
            body += (
                f"CREATE TRIGGER onboarding_immutable_{table}_{action.lower()} "
                f"BEFORE {action} ON {table} BEGIN "
                "SELECT RAISE(ABORT,'Onboarding and payment history is immutable'); END;\n"
            )
    return body


def apply_sqlite(engine):
    from .database import _check, transaction

    with transaction(engine) as conn:
        _check(conn)
        if installed(conn):
            validate(conn)
            return
        fragment = ""
        for line in sqlite_sql().splitlines(keepends=True):
            fragment += line
            if sqlite3.complete_statement(fragment):
                conn.exec_driver_sql(fragment)
                fragment = ""
        if fragment.strip():
            raise RuntimeError("Incomplete onboarding schema statement")
        conn.execute(text("INSERT INTO onboarding_versions VALUES(1,:hash)"), {"hash": digest()})
        _check(conn)


@lru_cache(maxsize=1)
def sqlite_objects():
    from .database import SCHEMA_PATH, UNIFIED_UPGRADE_PATH, _objects

    with sqlite3.connect(":memory:") as conn:
        conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
        conn.executescript(UNIFIED_UPGRADE_PATH.read_text(encoding="utf-8"))
        before = _objects(conn.execute("SELECT type,name,sql FROM sqlite_master"))
        conn.executescript(sqlite_sql())
        after = _objects(conn.execute("SELECT type,name,sql FROM sqlite_master"))
    return {key: value for key, value in after.items() if key not in before}
