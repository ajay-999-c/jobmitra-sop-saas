"""Manual import runs in the ATS process. No network or token access at startup."""

import sqlite3
from threading import Lock
from typing import Literal

from pydantic import BaseModel, ConfigDict

from ..common import AtsError
from .inbound.config import Problem, Settings

initializing = Lock()
processing = Lock()


class Selection(BaseModel):
    model_config = ConfigDict(extra="forbid")
    mode: Literal["since", "custom", "retry", "rerun"] = "since"
    from_date: str | None = None
    to_date: str | None = None
    from_time: str = "00:00"
    to_time: str = "23:59"
    run_id: int | None = None


def service(request):
    state = request.app.state
    with initializing:
        if not getattr(state, "inbox_sync", None):
            from jobmitra.modules.email_studio import gmail_service

            from .inbound.sync import Sync

            cfg = state.settings
            if not cfg.gmail_enabled or not cfg.gmail_token_file or not cfg.gmail_credentials_file:
                raise AtsError("Gmail sync is not configured. Saved messages are available.", 503)
            try:
                gmail_service.validate_configuration(cfg)
            except gmail_service.GmailError as exc:
                raise AtsError(exc.reason, 503) from None
            state.inbox_sync = Sync(Settings(cfg))
        return state.inbox_sync


def run(request, *, actor=None, selection=None, page=None):
    from .inbound import store

    try:
        importer = service(request)
        if page:
            return store.history(importer.settings, page)
        status = importer.status()
        status.pop("failures", None)
        if selection:
            if not status["authorized"]:
                raise AtsError("Ask the mailbox administrator to renew authorization.", 409)
            if status["busy"]:
                raise AtsError("Sync already running.", 409)
            from . import queue
            from .source import Inbox

            engine = request.app.state.ats_v2_engine
            limit = request.app.state.settings.resume_max_bytes

            def reconcile(stop):
                with processing:
                    box = Inbox(importer.settings.data)
                    failed = 0
                    while not stop.is_set():
                        result = queue.ingest(engine, box, limit)
                        failed += result["failed"]
                        if not result["more"] or not result["processed"]:
                            break
                    if failed:
                        importer.error = (
                            "Some messages need attention. Filter by Processing failed to retry."
                        )

            importer.start(
                selection.mode,
                actor=actor,
                reconcile=reconcile,
                **selection.model_dump(exclude={"mode"}),
            )
            return {"started": True}
        return status
    except Problem as exc:
        raise AtsError(str(exc), 409 if "already" in str(exc) else 422) from None
    except (ValueError, ImportError, OSError, KeyError, sqlite3.Error):
        raise AtsError("Sync unavailable. Check inbound Gmail configuration.", 503) from None
