"""Read-only placement-account plan; approved apply only creates missing empty accounts.

No amounts, terms, deadlines or receipts are inferred. Existing records are never
updated. Stop all writers and take a complete fresh backup before approved apply.
"""

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from migrate_onboarding_payments import backup_check  # noqa: E402

from jobmitra.core.config import Settings  # noqa: E402
from jobmitra.modules.ats_v2 import payments  # noqa: E402
from jobmitra.modules.ats_v2.postgres import (  # noqa: E402
    build_postgres_engine,
    validate_configuration,
    validate_postgres,
)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env-file", type=Path, default=Path(".env"))
    parser.add_argument("--expected-host", required=True)
    parser.add_argument("--expected-database", required=True)
    parser.add_argument("--expected-schema", required=True)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--approved-maintenance", action="store_true")
    parser.add_argument("--backup", type=Path)
    parser.add_argument("--backup-sha256")
    parser.add_argument("--pg-bin", type=Path)
    args = parser.parse_args()
    config = Settings(_env_file=args.env_file)
    validate_configuration(config)
    if (config.db_host, config.db_name, config.v12_postgres_schema) != (
        args.expected_host,
        args.expected_database,
        args.expected_schema,
    ):
        raise RuntimeError("Effective environment does not match the reviewed target")
    if args.apply:
        if not args.approved_maintenance or not args.backup or not args.backup_sha256:
            parser.error(
                "Apply requires approved maintenance, complete backup and reviewed SHA-256"
            )
        backup_check(args.backup, args.backup_sha256, args.pg_bin)
    engine = build_postgres_engine(config)
    try:
        validate_postgres(engine)
        result = payments.reconcile_accounts(
            engine,
            "MAINTENANCE_APPROVED (individual identity unverified)",
            apply=args.apply,
        )
    finally:
        engine.dispose()
    # No candidate names, contact data, credentials or document paths in console output.
    print(json.dumps(result))


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print("Reconciliation stopped:", type(error).__name__, getattr(error, "sqlstate", "") or "")
        raise SystemExit(1) from None
