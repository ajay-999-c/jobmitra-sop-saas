"""Aggregate-only check before migration. Never run the application or create review rows."""

import json
from collections import Counter

from sqlalchemy import event, text

from jobmitra.core.config import Settings

from ..database import begin_read
from ..postgres import build_postgres_engine
from . import extraction, matching, queue
from .source import Inbox


def inspect(settings):
    box = Inbox(settings.candidate_intake_root)
    engine = build_postgres_engine(settings)

    @event.listens_for(engine, "do_connect")
    def read_only(dialect, record, args, params):
        params["options"] += " -c default_transaction_read_only=on"

    try:
        with engine.connect() as conn:
            begin_read(conn)
            for setting in ("transaction_read_only", "default_transaction_read_only"):
                if conn.scalar(text("SHOW " + setting)) != "on":
                    raise RuntimeError("Read-only mode required.")
            contacts = queue.contacts(conn)
            jobs = matching.active(conn)
            rows = box.pending(0, 51)
            categories, sources, fields, conflicts, identities, suggestions = (
                Counter() for _ in range(6)
            )
            for start in range(0, min(len(rows), 50), 10):
                candidates = []
                for row in rows[start : start + 10]:
                    message = box.message(row["gmail_id"])
                    for item in extraction.applications(
                        box, message, contacts, settings.resume_max_bytes
                    ):
                        categories[item["category"]] += 1
                        sources[item["source"]] += 1
                        if item["category"] not in extraction.CATEGORIES[:4]:
                            continue
                        candidates.append(item)
                        fields.update(item["fields"].keys())
                        if item["suggested_file"]:
                            fields["resume_reference"] += 1
                        conflicts.update(k for k, v in item["evidence"].items() if v[0]["conflict"])
                        suggestions[len(matching.top(item, jobs))] += 1
                if candidates:
                    comparisons = matching.compare(conn, candidates, history=False, details=True)
                    identities.update(c["status"] for c in comparisons)
            return dict(
                read_only=True,
                messages=min(len(rows), 50),
                more=len(rows) > 50,
                active_jobs=len(jobs),
                categories=categories,
                sources=sources,
                candidate_fields=fields,
                conflicts=conflicts,
                master_matches=identities,
                suggestion_counts=suggestions,
            )
    finally:
        engine.dispose()


if __name__ == "__main__":
    try:
        print(json.dumps(inspect(Settings()), indent=2))
    except Exception as error:
        # Database driver errors may contain connection details. No traceback or inputs.
        raise SystemExit(f"Read-only inspection failed ({type(error).__name__}).") from None
