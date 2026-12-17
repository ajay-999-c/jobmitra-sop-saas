import sqlite3
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import FileResponse

from jobmitra.core.config import PROJECT_ENV_FILE
from jobmitra.core.workflow import same_origin

from ..common import AtsError
from ..router import AtsRoute
from ..unified_access import access
from ..unified_router import Store, enabled
from . import document, extraction, queue, review
from .source import Inbox


def authorized(request: Request):
    settings = request.app.state.settings
    if not settings.candidate_intake_root or settings.v12_backend != "postgresql":
        raise AtsError("Candidate Intake is disabled.", 404)
    request.state.intake_access = access(request)


def source(request: Request):
    try:
        return Inbox(request.app.state.settings.candidate_intake_root)
    except (ValueError, KeyError, OSError):
        raise AtsError("Check the private inbox directory.", 503) from None


router = APIRouter(route_class=AtsRoute, dependencies=[Depends(enabled), Depends(authorized)])
api = APIRouter(prefix="/api/v12/intake", route_class=AtsRoute, dependencies=[Depends(same_origin)])


@router.get("/workspace-v12/candidates/intake", include_in_schema=False)
def page():
    return FileResponse(
        PROJECT_ENV_FILE.parent / "src/jobmitra/templates/v12/intake.html",
        headers={
            "Content-Security-Policy": "default-src 'self'; object-src 'none'; "
            "frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
        },
    )


@api.get("")
def directory(request: Request, engine: Store, page: int = Query(1, ge=1, le=1000000)):
    with engine.connect() as conn:
        result = queue.browse(conn, source(request), {**request.query_params, "page": page})
    return dict(
        **result,
        fields=extraction.FIELDS,
        core=sorted(extraction.CORE),
        sources=extraction.SOURCES,
        categories=extraction.CATEGORIES,
    )


@api.post("/process")
def process(request: Request, engine: Store, retry: int | None = None, revision: int | None = None):
    try:
        return queue.ingest(
            engine, source(request), request.app.state.settings.resume_max_bytes, retry, revision
        )
    except sqlite3.Error:
        raise AtsError("The local inbox is unavailable.", 503) from None


@api.get("/{aid}")
def details(request: Request, engine: Store, aid: int):
    with engine.connect() as conn:
        return review.details(conn, source(request), aid)


@api.post("/{aid}/check")
def check(request: Request, engine: Store, aid: int, data: review.Decision):
    with engine.connect() as conn:
        return review.details(conn, source(request), aid, data)


@api.get("/{aid}/preview/{fid}")
def preview(request: Request, engine: Store, aid: int, fid: int):
    box = source(request)
    with engine.connect() as conn:
        row = queue.get(conn, box, aid)
    file = review.selected(row["payload"], fid)
    state, content = document.parse(
        box, row["gmail_id"], file, request.app.state.settings.resume_max_bytes
    )
    return {"status": state, "text": content}


@api.post("/{aid}/decision")
def decide(request: Request, engine: Store, aid: int, data: review.Decision):
    if not (key := request.headers.get("Idempotency-Key")):
        raise AtsError("Supply an idempotency key.")
    return review.decide(
        engine,
        source(request),
        request.app.state.settings,
        aid,
        data,
        request.state.intake_access,
        UUID(key),
    )


router.include_router(api)
