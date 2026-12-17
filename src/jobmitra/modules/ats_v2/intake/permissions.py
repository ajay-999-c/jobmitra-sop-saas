"""V12 access is necessary but never sufficient to read a mailbox."""

import hashlib
import json
import secrets
import time
from dataclasses import dataclass
from threading import Lock

from fastapi import Request
from pydantic import SecretStr

from ..common import AtsError
from ..unified_access import access
from .review import Decision

COOKIE = "jm_inbound_session"
ALL = frozenset({"applications", "mailbox", "sync", "download", "register", "assign"})
mutex = Lock()


@dataclass(frozen=True)
class Principal:
    name: str
    rights: frozenset
    role: str

    def require(self, *rights):
        if not set(rights) <= self.rights:
            raise AtsError("Mailbox permission required.", 403)


def users(request):
    raw = request.app.state.settings.gmail_inbox_users
    try:
        entries = json.loads(raw.get_secret_value()) if raw else {}
        if not isinstance(entries, dict):
            raise ValueError
        return entries
    except (ValueError, TypeError):
        raise AtsError("Ask the administrator to check inbox permissions.", 503) from None


def unlock(request, response, key: SecretStr):
    access(request)
    if request.url.scheme != "https":
        raise AtsError("Use a secure HTTPS connection for mailbox sign-in.", 403)
    if len(key.get_secret_value()) < 32:
        raise AtsError("Invalid personal mailbox key.", 403)
    digest = hashlib.sha256(key.get_secret_value().encode()).hexdigest()
    for name, entry in users(request).items():
        if not isinstance(entry, dict) or not name.strip() or len(name) > 120:
            continue
        if secrets.compare_digest(str(entry.get("sha256", "")).encode(), digest.encode()):
            token = secrets.token_urlsafe(40)
            with mutex:
                sessions = getattr(request.app.state, "inbox_sessions", {})
                sessions = {k: v for k, v in sessions.items() if v[1] > time.monotonic()}
                if len(sessions) >= 256:
                    raise AtsError("Too many active inbox sessions.", 429)
                sessions[token] = (name, time.monotonic() + 14400, digest)
                request.app.state.inbox_sessions = sessions
            response.set_cookie(
                COOKIE,
                token,
                secure=True,
                httponly=True,
                samesite="strict",
                path="/api/v12/intake",
                max_age=14400,
            )
            return {"unlocked": True}
    raise AtsError("Invalid personal mailbox key.", 403)


def principal(request: Request):
    settings = request.app.state.settings
    role = access(request)
    if (
        role == "LOCAL_DEVELOPMENT"
        and settings.gmail_inbox_preview
        and settings.db_host.startswith("/private/tmp/jobmitra-intake-")
        and settings.db_name in {"intake_preview", "intake_test", "inbox_review"}
    ):
        return Principal("Local reviewer", ALL, role)
    token = request.cookies.get(COOKIE)
    with mutex:
        session = getattr(request.app.state, "inbox_sessions", {}).get(token)
    if session and session[1] > time.monotonic() and request.url.scheme == "https":
        name, _, digest = session
        entry = users(request).get(name, {})
        if isinstance(entry, dict) and entry.get("sha256") == digest:
            rights = entry.get("permissions")
            if isinstance(rights, list) and all(r in ALL for r in rights):
                return Principal(name, frozenset(rights), role)
    raise AtsError("Unlock Gmail Inbox with your personal mailbox key.", 403, "INBOX_LOCKED")


def visible(row):
    from .extraction import CATEGORIES

    item = row["payload"]
    return (
        item.get("released") is True
        and item["category"] in CATEGORIES[:4]
        and row["status"] != "NOT_A_CANDIDATE"
    )


def authorize_decision(user: Principal, d: Decision):
    user.require("applications", "register")
    if d.action == "hold":
        raise AtsError("Use Save draft to keep this application in the review queue.")
    if d.action == "add":
        user.require("assign")
    if d.release is not None:
        user.require("mailbox")
    return d.model_copy(update={"actor_name": user.name})
