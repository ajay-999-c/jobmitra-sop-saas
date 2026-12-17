"""All inbound operations use V12 access plus a separate mailbox capability."""

import sqlite3
from contextlib import contextmanager
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response
from pydantic import BaseModel, SecretStr

from jobmitra.core.workflow import same_origin

from ..common import AtsError
from ..database import begin_read
from ..router import AtsRoute
from ..unified_router import Store, enabled
from . import document, extraction, mail, permissions, queue, review
from .source import Inbox

router = APIRouter(
    prefix="/api/v12/intake",
    route_class=AtsRoute,
    dependencies=[Depends(enabled), Depends(same_origin)],
)


class Login(BaseModel):
    key: SecretStr


@router.post("/unlock")
def unlock(data: Login, request: Request, response: Response):
    return permissions.unlock(request, response, data.key)


@router.post("/lock")
def lock(request: Request, response: Response):
    with permissions.mutex:
        getattr(request.app.state, "inbox_sessions", {}).pop(
            request.cookies.get(permissions.COOKIE), None
        )
    response.delete_cookie(permissions.COOKIE, path="/api/v12/intake")
    return {"locked": True}


@router.get("/access")
def capabilities(request: Request):
    user = permissions.principal(request)
    return dict(
        name=user.name, rights=sorted(user.rights), preview=user.role == "LOCAL_DEVELOPMENT"
    )


@router.get("/sync")
def status(request: Request):
    return mail.run(request, permissions.principal(request))


@router.get("/history")
def history(request: Request, page: int = Query(1, ge=1, le=1000000)):
    return mail.run(request, permissions.principal(request), page=page)


@router.post("/sync")
def sync(request: Request, data: mail.Selection):
    return mail.run(request, permissions.principal(request), selection=data)


def source(request: Request):
    user = permissions.principal(request)
    user.require("applications")
    try:
        box = Inbox(request.app.state.settings.candidate_intake_root)
        box.restricted = "mailbox" not in user.rights
        box.user = user
        return box
    except (ValueError, KeyError, OSError):
        raise AtsError("Check the private inbox directory.", 503) from None


@contextmanager
def bounded():
    if not mail.processing.acquire(blocking=False):
        raise AtsError("Email processing is already running. Retry shortly.", 409)
    try:
        yield
    except sqlite3.Error:
        raise AtsError("Local mail storage is unavailable.", 503) from None
    finally:
        mail.processing.release()


@router.get("")
def directory(request: Request, engine: Store, page: int = Query(1, ge=1, le=1000000)):
    box = source(request)
    try:
        with engine.connect() as conn:
            begin_read(conn)
            result = queue.browse(conn, box, {**request.query_params, "page": page})
    except sqlite3.Error:
        raise AtsError("Local email search is unavailable.", 503) from None
    return dict(
        **result,
        fields=extraction.FIELDS,
        core=sorted(extraction.CORE),
        sources=extraction.SOURCES,
        categories=extraction.CATEGORIES,
    )


@router.post("/index")
def headers(request: Request, engine: Store, after: int = Query(0, ge=0), repair: bool = False):
    box = source(request)
    box.user.require("mailbox")
    with bounded():
        return queue.index(engine, box, after, repair=repair)


@router.post("/process")
def process(request: Request, engine: Store, retry: int | None = None, revision: int | None = None):
    box = source(request)
    box.user.require("mailbox")
    with bounded():
        return queue.ingest(
            engine, box, request.app.state.settings.resume_max_bytes, retry, revision
        )


@router.get("/{aid}")
def details(request: Request, engine: Store, aid: int):
    box = source(request)
    with engine.connect() as conn:
        return review.details(conn, box, aid)


@router.post("/{aid}/check")
def check(request: Request, engine: Store, aid: int, data: review.Decision):
    box = source(request)
    with engine.connect() as conn:
        result = review.details(conn, box, aid, data)
        return {k: result[k] for k in ("id", "jobs", "comparison", "candidate_id")}


@router.get("/{aid}/preview/{fid}")
def preview(request: Request, engine: Store, aid: int, fid: int):
    box = source(request)
    with engine.connect() as conn:
        row = queue.get(conn, box, aid)
    file = review.selected(row["payload"], fid)
    with bounded():
        state, content = document.parse(
            box, row["gmail_id"], file, request.app.state.settings.resume_max_bytes
        )
        return {"status": state, "text": content}


@router.get("/{aid}/download/{fid}")
def download(request: Request, engine: Store, aid: int, fid: int):
    box = source(request)
    box.user.require("download")
    with engine.connect() as conn:
        row = queue.get(conn, box, aid)
    file = review.selected(row["payload"], fid)
    data = box.attachment(row["gmail_id"], file, request.app.state.settings.resume_max_bytes)
    ext = file["extension"]
    if ext not in {"pdf", "docx"}:
        raise AtsError("Unsupported attachment.")
    return Response(
        data,
        media_type="application/octet-stream",
        headers={"Content-Disposition": f'attachment; filename="resume-{fid}.{ext}"'},
    )


@router.post("/{aid}/decision")
def decide(request: Request, engine: Store, aid: int, data: review.Decision):
    box = source(request)
    data = permissions.authorize_decision(box.user, data)
    if not (key := request.headers.get("Idempotency-Key")):
        raise AtsError("Supply an idempotency key.")
    return review.decide(
        engine, box, request.app.state.settings, aid, data, box.user.role, UUID(key)
    )
