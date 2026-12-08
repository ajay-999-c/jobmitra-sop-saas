"""Reviewed date guards, installed explicitly; never by startup."""

import hashlib
from pathlib import Path

from sqlalchemy import text

from .common import AtsError
from .database import has_table

TABLE = "joining_date_versions"
VERSION = 2
TRIGGERS = {(TABLE, "joining_manifest_guard"), (TABLE, "joining_manifest_no_truncate")}


def source():
    # Version 1 remains immutable and valid for existing installations.
    return Path(__file__).with_name("joining_date_v1.sql").read_bytes().replace(b"\r\n", b"\n")


def digest():
    return hashlib.sha256(source()).hexdigest()


def policy_source():
    return Path(__file__).with_name("joining_date_v2.sql").read_bytes().replace(b"\r\n", b"\n")


def policy_digest():
    return hashlib.sha256(policy_source()).hexdigest()


def markers(version=VERSION):
    return [(1, digest())] + ([(2, policy_digest())] if version == 2 else [])


def guard_body(sql):
    fragment = sql[sql.index("FUNCTION __V12_SCHEMA__.guard_record()") :]
    return fragment.split("AS $$", 1)[1].split("$$;", 1)[0]


def expected_guard(schema, *, original=False, version=1):
    sql = (
        Path(__file__).with_name("postgres_rules.sql").read_text(encoding="utf-8")
        if original
        else (policy_source() if version == 2 else source()).decode("utf-8")
    )
    return guard_body(sql).replace("__V12_SCHEMA__", schema)


def installed(conn):
    return conn.dialect.name == "postgresql" and has_table(conn, TABLE)


def validate(conn):
    schema = conn.engine._v12_schema
    marker = conn.execute(
        text("SELECT version,definition_sha256 FROM joining_date_versions ORDER BY version")
    ).all()
    version = 2 if marker == markers() else 1
    body = conn.execute(
        text(
            "SELECT p.prosrc,p.proconfig,p.prosecdef FROM pg_catalog.pg_proc p "
            "JOIN pg_catalog.pg_namespace n ON n.oid=p.pronamespace "
            "WHERE n.nspname=:s AND p.proname='guard_record' AND p.pronargs=0"
        ),
        {"s": schema},
    ).one()
    if marker != markers(version) or tuple(body) != (
        expected_guard(schema, version=version),
        ["search_path=pg_catalog"],
        False,
    ):
        raise RuntimeError("Joining-date extension manifest or guard mismatch.")
    return version


def ready(conn):
    return installed(conn) and validate(conn) == VERSION


def require(conn):
    if not ready(conn):
        raise AtsError(
            "The reviewed joining-date calendar policy migration is required (version 2). "
            "No automatic migration was run.",
            503,
        )


def apply_postgres(conn, schema):
    from .postgres import checked_schema

    checked_schema(schema)
    if conn.info.transaction_status.name != "INTRANS":
        raise RuntimeError("An explicit caller-owned transaction is required.")
    exists = conn.execute("SELECT to_regclass(%s)", (schema + "." + TABLE,)).fetchone()[0]
    marker = (
        conn.execute(f'SELECT * FROM "{schema}".{TABLE} ORDER BY version').fetchall()
        if exists
        else []
    )
    if exists and marker not in (markers(1), markers()):
        raise RuntimeError("Joining-date extension manifest mismatch.")
    version = 2 if marker == markers() else 1
    current = conn.execute(
        "SELECT p.prosrc,p.proconfig,p.prosecdef FROM pg_proc p JOIN pg_namespace n "
        "ON n.oid=p.pronamespace WHERE n.nspname=%s AND p.proname='guard_record' "
        "AND p.pronargs=0",
        (schema,),
    ).fetchone()
    if current != (
        expected_guard(schema, original=not exists, version=version),
        ["search_path=pg_catalog"],
        False,
    ):
        raise RuntimeError("Existing business guard differs from the reviewed definition.")
    if version == 2:
        return
    if not conn.execute("SELECT to_regclass(%s)", (schema + ".onboarding_versions",)).fetchone()[0]:
        raise RuntimeError("The existing onboarding migration must already be installed.")
    if not exists:
        conn.execute(source().decode("utf-8").replace("__V12_SCHEMA__", schema), prepare=False)
        conn.execute(f'INSERT INTO "{schema}".{TABLE} VALUES (1,%s)', (digest(),))
    # Refuse an unfamiliar metadata constraint before changing its version range.
    constraint = conn.execute(
        "SELECT pg_get_constraintdef(oid) FROM pg_constraint "
        "WHERE conrelid=%s::regclass AND conname='joining_date_versions_version_check'",
        (schema + "." + TABLE,),
    ).fetchone()
    if constraint != ("CHECK ((version = 1))",):
        raise RuntimeError("Joining-date version constraint differs from the reviewed definition.")
    conn.execute(policy_source().decode("utf-8").replace("__V12_SCHEMA__", schema), prepare=False)
    conn.execute(f'INSERT INTO "{schema}".{TABLE} VALUES (2,%s)', (policy_digest(),))
