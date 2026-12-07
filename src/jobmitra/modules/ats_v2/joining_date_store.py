"""Reviewed date-correction guard, installed explicitly; never by startup."""

import hashlib
from pathlib import Path

from sqlalchemy import text

from .common import AtsError
from .database import has_table

TABLE = "joining_date_versions"
TRIGGERS = {(TABLE, "joining_manifest_guard"), (TABLE, "joining_manifest_no_truncate")}


def source():
    return Path(__file__).with_name("joining_date_v1.sql").read_bytes().replace(b"\r\n", b"\n")


def digest():
    return hashlib.sha256(source()).hexdigest()


def guard_body(sql):
    fragment = sql[sql.index("FUNCTION __V12_SCHEMA__.guard_record()") :]
    return fragment.split("AS $$", 1)[1].split("$$;", 1)[0]


def expected_guard(schema, *, original=False):
    sql = (
        Path(__file__).with_name("postgres_rules.sql").read_text(encoding="utf-8")
        if original
        else source().decode("utf-8")
    )
    return guard_body(sql).replace("__V12_SCHEMA__", schema)


def installed(conn):
    return conn.dialect.name == "postgresql" and has_table(conn, TABLE)


def validate(conn):
    schema = conn.engine._v12_schema
    marker = conn.execute(text("SELECT version,definition_sha256 FROM joining_date_versions")).all()
    body = conn.execute(
        text(
            "SELECT p.prosrc,p.proconfig,p.prosecdef FROM pg_catalog.pg_proc p "
            "JOIN pg_catalog.pg_namespace n ON n.oid=p.pronamespace "
            "WHERE n.nspname=:s AND p.proname='guard_record' AND p.pronargs=0"
        ),
        {"s": schema},
    ).one()
    if marker != [(1, digest())] or tuple(body) != (
        expected_guard(schema),
        ["search_path=pg_catalog"],
        False,
    ):
        raise RuntimeError("Joining-date extension manifest or guard mismatch.")


def require(conn):
    if not installed(conn):
        raise AtsError(
            "The reviewed joining-date correction migration is required. "
            "No automatic migration was run.",
            503,
        )
    validate(conn)


def apply_postgres(conn, schema):
    from .postgres import checked_schema

    checked_schema(schema)
    if conn.info.transaction_status.name != "INTRANS":
        raise RuntimeError("An explicit caller-owned transaction is required.")
    exists = conn.execute("SELECT to_regclass(%s)", (schema + "." + TABLE,)).fetchone()[0]
    current = conn.execute(
        "SELECT p.prosrc,p.proconfig,p.prosecdef FROM pg_proc p JOIN pg_namespace n "
        "ON n.oid=p.pronamespace WHERE n.nspname=%s AND p.proname='guard_record' "
        "AND p.pronargs=0",
        (schema,),
    ).fetchone()
    if current != (expected_guard(schema, original=not exists), ["search_path=pg_catalog"], False):
        raise RuntimeError("Existing business guard differs from the reviewed definition.")
    if exists:
        if conn.execute(f'SELECT * FROM "{schema}".{TABLE}').fetchall() != [(1, digest())]:
            raise RuntimeError("Joining-date extension manifest mismatch.")
        return
    if not conn.execute("SELECT to_regclass(%s)", (schema + ".onboarding_versions",)).fetchone()[0]:
        raise RuntimeError("The existing onboarding migration must already be installed.")
    conn.execute(source().decode("utf-8").replace("__V12_SCHEMA__", schema), prepare=False)
    conn.execute(f'INSERT INTO "{schema}".{TABLE} VALUES (1,%s)', (digest(),))
