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
    mode: Literal["last24", "since", "custom", "retry", "rerun"] = "last24"
    from_date: str | None = None
    to_date: str | None = None
    from_time: str = "00:00"
    to_time: str = "23:59"
    run_id: int | None = None


def service(request):
    state = request.app.state
    with initializing:
        if not getattr(state, "inbox_sync", None):
            from .inbound.sync import Sync

            cfg = state.settings
            folder = cfg.gmail_inbox_secrets
            if not folder or not folder.is_dir():
                raise AtsError(
                    "Inbound Gmail is not configured. Saved messages are available.", 503
                )
            token = folder / "token.json"
            if any(
                path
                and path.resolve() in {token.resolve(), (folder / "credentials.json").resolve()}
                for path in (cfg.gmail_token_file, cfg.gmail_credentials_file)
            ):
                raise AtsError("Use separate inbound and outgoing tokens.", 503)
            settings = Settings(
                folder / "credentials.json",
                token,
                cfg.candidate_intake_root,
                expected=cfg.gmail_inbox_expected.lower(),
                max_mb=cfg.gmail_inbox_max_mb,
            )
            state.inbox_sync = Sync(settings)
        return state.inbox_sync


def run(request, user, *, selection=None, page=None):
    from .inbound import store

    try:
        if selection or page:
            user.require("sync")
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
            importer.start(selection.mode, **selection.model_dump(exclude={"mode"}))
            return {"started": True}
        if "sync" not in user.rights:
            return {k: status[k] for k in ("authorized", "busy", "last", "mailbox")}
        return status
    except Problem as exc:
        raise AtsError(str(exc), 409 if "already" in str(exc) else 422) from None
    except (ValueError, ImportError, OSError, KeyError, sqlite3.Error):
        raise AtsError("Sync unavailable. Check inbound Gmail configuration.", 503) from None
