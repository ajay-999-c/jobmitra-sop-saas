"""Explicit audited joining-date correction migration; never imported by application startup.

Default is read-only inspection. Writes require --apply, exact target identity,
a fresh complete archive and its approved SHA-256. Caller owns one transaction.
"""

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import psycopg  # noqa: E402
from migrate_onboarding_payments import (  # noqa: E402
    RollbackProbe,
    backup_check,
    inventory,
    quote,
    snapshot,
)

from jobmitra.core.config import Settings  # noqa: E402
from jobmitra.modules.ats_v2 import joining_date_store  # noqa: E402
from jobmitra.modules.ats_v2.postgres import (  # noqa: E402
    build_postgres_engine,
    checked_schema,
    validate_configuration,
    validate_postgres,
)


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
            # An existing version-1 metadata row is preserved; only version 2 may
            # be appended. Every business table retains exact counts/IDs/fields.
            business_tables = [t for t in tables if t[:2] != (schema, joining_date_store.TABLE)]
            prior_markers = (
                conn.execute(
                    f"SELECT * FROM {quote(schema)}.joining_date_versions ORDER BY version"
                ).fetchall()
                if any(t[:2] == (schema, joining_date_store.TABLE) for t in tables)
                else []
            )
            before = snapshot(conn, business_tables)
            joining_date_store.apply_postgres(conn, schema)
            # The repeat path verifies the installed guard body and manifest before COMMIT.
            joining_date_store.apply_postgres(conn, schema)
            after = snapshot(conn, business_tables)
            if before != after:
                raise RuntimeError("Original business rows, IDs or field fingerprints changed")
            marker = conn.execute(
                f"SELECT version,definition_sha256 FROM {quote(schema)}.joining_date_versions "
                "ORDER BY version"
            ).fetchall()
            if marker != joining_date_store.markers() or any(
                row not in marker for row in prior_markers
            ):
                raise RuntimeError("New extension manifest validation failed")
            actual = set(
                conn.execute(
                    """SELECT c.relname,t.tgname FROM pg_trigger t
                JOIN pg_class c ON c.oid=t.tgrelid JOIN pg_namespace n ON n.oid=c.relnamespace
                WHERE n.nspname=%s AND NOT t.tgisinternal AND t.tgenabled='O'""",
                    (schema,),
                ).fetchall()
            )
            if not joining_date_store.TRIGGERS <= actual:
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
            "version": joining_date_store.VERSION,
            "definition_sha256": joining_date_store.policy_digest(),
            "original_tables_checked": len(tables),
            "original_counts_ids_fields_preserved": True,
            "before": before,
            "after": after,
        }
    except RollbackProbe:
        return {
            "status": "ROLLBACK_REHEARSED",
            "original_counts_ids_fields_preserved": snapshot(conn, business_tables) == before,
            "extension_absent": conn.execute(
                "SELECT to_regclass(%s)", (schema + ".joining_date_versions",)
            ).fetchone()[0]
            is None,
        }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env-file", type=Path, default=Path(".env"))
    parser.add_argument("--expected-host", required=True)
    parser.add_argument("--expected-port", type=int, default=5432)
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
    if (s.db_host, s.db_port, s.db_name, s.v12_postgres_schema) != (
        args.expected_host,
        args.expected_port,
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
                    "port": s.db_port,
                    "database": s.db_name,
                    "schema": s.v12_postgres_schema,
                    "migration_sha256": joining_date_store.policy_digest(),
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
