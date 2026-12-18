"""Use the existing V12 authorization boundary for every inbound operation."""

import hashlib
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response
from sqlalchemy import text

from jobmitra.core.workflow import same_origin

from .. import resumes
from ..common import AtsError
from ..database import begin_read
from ..router import AtsRoute
from ..unified_access import access
from ..unified_router import Store, enabled
from . import document, extraction, mail, queue, review
from .source import Inbox


def workspace_role(request: Request) -> str:
    return access(request)


def audit_actor(request: Request, role: str) -> str:
    """Shared capabilities identify a role. Never trust a submitted reviewer name."""
    from jobmitra.core.local_v12 import LOCAL_ACTOR
    from jobmitra.core.office_lan import OFFICE_ACTOR
    from jobmitra.core.remote_access import verified

    if verified(request.scope):
        email = request.state.remote_access_email
        if email and len(email) <= 120:
            return email
    return {
        "OFFICE_LAN": OFFICE_ACTOR,
        "LOCAL_DEVELOPMENT": LOCAL_ACTOR,
        "OPERATOR_TOKEN": "Shared ATS operator",
        "SUPERVISOR_TOKEN": "Shared ATS supervisor",
    }[role]


Role = Annotated[str, Depends(workspace_role)]
router = APIRouter(
    prefix="/api/v12/intake",
    route_class=AtsRoute,
    dependencies=[Depends(enabled), Depends(same_origin), Depends(workspace_role)],
)


@router.get("/sync")
def status(request: Request):
    return mail.run(request)


@router.get("/history")
def history(request: Request, page: int = Query(1, ge=1, le=1000000)):
    return mail.run(request, page=page)


@router.post("/sync")
def sync(request: Request, data: mail.Selection, role: Role):
    return mail.run(request, actor=audit_actor(request, role), selection=data)


def source(request: Request):
    try:
        return Inbox(request.app.state.settings.candidate_intake_root)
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
    with bounded():
        return queue.index(engine, box, after, repair=repair)


@router.post("/process")
def process(request: Request, engine: Store, retry: int | None = None, revision: int | None = None):
    box = source(request)
    with bounded():
        return queue.ingest(
            engine, box, request.app.state.settings.resume_max_bytes, retry, revision
        )


@router.get("/profiles/{cid}/versions")
def versions(cid: int, engine: Store):
    with engine.connect() as conn:
        begin_read(conn)
        return [
            dict(r)
            for r in conn.execute(
                text("""SELECT id,created_at,is_current,
            storage_path IS NOT NULL AS available, row_number() OVER (ORDER BY id) AS version
            FROM candidate_resumes WHERE candidate_id=:cid AND resume_kind='ORIGINAL'
            ORDER BY id DESC"""),
                {"cid": cid},
            ).mappings()
        ]


@router.get("/profiles/{cid}/versions/{rid}/preview")
def version_preview(request: Request, engine: Store, cid: int, rid: int):
    cfg = request.app.state.settings
    with bounded():
        raw, _, filename = resumes.download_bytes(engine, cid, rid, cfg.ats_v2_resume_storage_root)
        ext = Path(filename).suffix.lower().lstrip(".")
        if ext not in {"pdf", "docx"} or len(raw) > cfg.resume_max_bytes:
            raise AtsError("Preview unavailable for this version.")
        file = dict(extension=ext, sha256=hashlib.sha256(raw).hexdigest())
        status, content = document.cached_text(source(request), file, raw)
        return dict(status=status, text=content)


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
def decide(request: Request, engine: Store, aid: int, data: review.Decision, role: Role):
    box = source(request)
    if data.action == "hold":
        raise AtsError("Use Save draft to keep this application in the review queue.")
    data = data.model_copy(update={"actor_name": audit_actor(request, role)})
    if not (key := request.headers.get("Idempotency-Key")):
        raise AtsError("Supply an idempotency key.")
    return review.decide(engine, box, request.app.state.settings, aid, data, role, UUID(key))
