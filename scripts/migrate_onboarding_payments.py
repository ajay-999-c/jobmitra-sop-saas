"""Explicit additive onboarding migration; never imported by application startup.

Default is read-only inspection. Writes require --apply, exact target identity,
a fresh complete archive and its approved SHA-256. Caller owns one transaction.
"""

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import psycopg  # noqa: E402

from jobmitra.core.config import Settings  # noqa: E402
from jobmitra.modules.ats_v2 import onboarding_store  # noqa: E402
from jobmitra.modules.ats_v2.postgres import (  # noqa: E402
    build_postgres_engine,
    checked_schema,
    validate_configuration,
    validate_postgres,
)


class RollbackProbe(Exception):
    pass


def quote(value):
    return '"' + value.replace('"', '""') + '"'


def inventory(conn):
    result = []
    for schema, table in conn.execute("""SELECT n.nspname,c.relname FROM pg_class c
        JOIN pg_namespace n ON n.oid=c.relnamespace WHERE c.relkind IN ('r','p')
        AND n.nspname NOT IN ('pg_catalog','information_schema')
        AND n.nspname NOT LIKE 'pg_toast%%' AND n.nspname NOT LIKE 'pg_temp%%'
        ORDER BY n.nspname,c.relname"""):
        name = quote(schema) + "." + quote(table)
        cols = [
            r[0]
            for r in conn.execute(
                "SELECT attname FROM pg_attribute WHERE "
                "attrelid=%s::regclass AND attnum>0 AND NOT attisdropped ORDER BY attnum",
                (name,),
            )
        ]
        keys = [
            r[0]
            for r in conn.execute(
                """SELECT a.attname FROM pg_index i
            CROSS JOIN LATERAL unnest(i.indkey) WITH ORDINALITY k(attnum,position)
            JOIN pg_attribute a ON a.attrelid=i.indrelid AND a.attnum=k.attnum
            WHERE i.indrelid=%s::regclass AND i.indisprimary ORDER BY k.position""",
                (name,),
            )
        ]
        result.append((schema, table, cols, keys))
    return result


def rows_digest(rows):
    digest = hashlib.sha256()
    for value in sorted(r[0].encode("utf-8") for r in rows):
        digest.update(len(value).to_bytes(8, "big"))
        digest.update(value)
    return digest.hexdigest()


def snapshot(conn, tables):
    result = {}
    for schema, table, cols, keys in tables:
        name = quote(schema) + "." + quote(table)
        rows = conn.execute(
            "SELECT to_jsonb(t)::text FROM (SELECT "
            + ",".join(map(quote, cols))
            + " FROM "
            + name
            + ") t"
        ).fetchall()
        ids = (
            conn.execute(
                "SELECT to_jsonb(t)::text FROM (SELECT "
                + ",".join(map(quote, keys))
                + " FROM "
                + name
                + ") t"
            ).fetchall()
            if keys
            else rows
        )
        result[schema + "." + table] = {
            "count": len(rows),
            "sha256": rows_digest(rows),
            "identity_sha256": rows_digest(ids),
        }
    return result


def backup_check(path, expected, pg_bin=None):
    path = Path(path)
    if (
        not path.is_file()
        or path.stat().st_size == 0
        or not 0 <= time.time() - path.stat().st_mtime < 86400
    ):
        raise RuntimeError("A fresh nonempty PostgreSQL archive is required")
    if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
        raise RuntimeError("Backup SHA-256 mismatch")
    program = str(Path(pg_bin) / "pg_restore") if pg_bin else shutil.which("pg_restore")
    if not program:
        raise RuntimeError("PostgreSQL pg_restore must be available for full archive validation")
    for arguments in [
        ["--list"],
        ["--file", str(Path("/dev/null") if sys.platform != "win32" else Path("NUL"))],
    ]:
        result = subprocess.run([program, *arguments, str(path)], capture_output=True)
        if result.returncode:
            raise RuntimeError("PostgreSQL archive failed complete read validation")


def apply(conn, schema, *, rollback_probe=False):
    checked_schema(schema)
    if conn.info.transaction_status.name != "IDLE":
        raise RuntimeError("Migration runner requires an idle autocommit connection")
    try:
        with conn.transaction():
            conn.execute("SET LOCAL lock_timeout='10s'")
            conn.execute("SET LOCAL statement_timeout='120s'")
            conn.execute("SELECT pg_advisory_xact_lock(hashtext(%s),12012)", (schema,))
            conn.execute("SELECT pg_advisory_xact_lock(12012,11)")
            tables = inventory(conn)
            before = snapshot(conn, tables)
            onboarding_store.apply_postgres(conn, schema)
            after = snapshot(conn, tables)
            if before != after:
                raise RuntimeError("Original business rows, IDs or field fingerprints changed")
            marker = conn.execute(
                f"SELECT version,definition_sha256 FROM {quote(schema)}.onboarding_versions"
            ).fetchall()
            if marker != [(1, onboarding_store.digest())]:
                raise RuntimeError("New extension manifest validation failed")
            actual = set(
                conn.execute(
                    """SELECT c.relname,t.tgname FROM pg_trigger t
                JOIN pg_class c ON c.oid=t.tgrelid JOIN pg_namespace n ON n.oid=c.relnamespace
                WHERE n.nspname=%s AND NOT t.tgisinternal AND t.tgenabled='O'""",
                    (schema,),
                ).fetchall()
            )
            if not onboarding_store.postgres_triggers() <= actual:
                raise RuntimeError("New extension trigger inventory validation failed")
            if conn.execute(
                "SELECT count(*) FROM pg_constraint c JOIN pg_namespace n ON n.oid=c.connamespace "
                "WHERE n.nspname=%s AND NOT c.convalidated",
                (schema,),
            ).fetchone()[0]:
                raise RuntimeError("Unvalidated foreign key or check constraint")
            if rollback_probe:
                raise RollbackProbe()
        return {
            "status": "MIGRATION_RECONCILED",
            "schema": schema,
            "version": 1,
            "definition_sha256": onboarding_store.digest(),
            "original_tables_checked": len(tables),
            "original_counts_ids_fields_preserved": True,
            "before": before,
            "after": after,
        }
    except RollbackProbe:
        return {
            "status": "ROLLBACK_REHEARSED",
            "original_counts_ids_fields_preserved": snapshot(conn, tables) == before,
            "extension_absent": conn.execute(
                "SELECT to_regclass(%s)", (schema + ".onboarding_versions",)
            ).fetchone()[0]
            is None,
        }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env-file", type=Path, default=Path(".env"))
    parser.add_argument("--expected-host", required=True)
    parser.add_argument("--expected-database", required=True)
    parser.add_argument("--expected-schema", required=True)
    parser.add_argument("--backup", type=Path)
    parser.add_argument("--backup-sha256")
    parser.add_argument("--pg-bin", type=Path)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--approved-maintenance", action="store_true")
    parser.add_argument("--rollback-probe", action="store_true")
    args = parser.parse_args()
    s = Settings(_env_file=args.env_file)
    validate_configuration(s)
    if (s.db_host, s.db_name, s.v12_postgres_schema) != (
        args.expected_host,
        args.expected_database,
        args.expected_schema,
    ):
        raise RuntimeError("Effective private environment does not match the reviewed target")
    engine = build_postgres_engine(s)
    try:
        validate_postgres(engine)
    finally:
        engine.dispose()
    if not args.apply:
        print(
            json.dumps(
                {
                    "status": "READ_ONLY_PREFLIGHT_PASSED",
                    "host": s.db_host,
                    "database": s.db_name,
                    "schema": s.v12_postgres_schema,
                    "migration_sha256": onboarding_store.digest(),
                }
            )
        )
        return
    if not args.approved_maintenance or not args.backup or not args.backup_sha256:
        parser.error(
            "Apply requires approved maintenance, a complete backup and its reviewed checksum"
        )
    backup_check(args.backup, args.backup_sha256, args.pg_bin)
    with psycopg.connect(
        host=s.db_host,
        port=s.db_port,
        dbname=s.db_name,
        user=s.db_user,
        password=s.db_password.get_secret_value(),
        sslmode=s.db_sslmode,
        connect_timeout=8,
        autocommit=True,
    ) as conn:
        result = apply(conn, s.v12_postgres_schema, rollback_probe=args.rollback_probe)
    engine = build_postgres_engine(s)
    try:
        validate_postgres(engine)
    finally:
        engine.dispose()
    print(json.dumps({k: v for k, v in result.items() if k not in {"before", "after"}}))


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        # Never expose DB URLs, credentials, row contents or validation inputs.
        print("Migration stopped:", type(error).__name__, getattr(error, "sqlstate", "") or "")
        raise SystemExit(1) from None
