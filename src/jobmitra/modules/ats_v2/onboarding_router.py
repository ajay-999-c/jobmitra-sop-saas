from uuid import UUID

from fastapi import APIRouter, Depends, Request
from fastapi.responses import Response

from jobmitra.core.workflow import same_origin

from . import mou_documents, offer_documents, onboarding
from .common import AtsError
from .router import AtsRoute
from .unified_access import access
from .unified_router import Store

router = APIRouter(
    prefix="/jobs/{job_id}/candidates/{candidate_id}/onboarding", route_class=AtsRoute
)


@router.get("")
def state(job_id: int, candidate_id: int, engine: Store):
    return onboarding.state(engine, job_id, candidate_id)


@router.post("", dependencies=[Depends(same_origin)])
def act(job_id: int, candidate_id: int, data: onboarding.Action, request: Request, engine: Store):
    if request.headers.get("Idempotency-Key") != str(data.idempotency_key):
        raise AtsError("Onboarding request references must match.")
    return onboarding.act(engine, job_id, candidate_id, data, access(request))


@router.get("/offer")
def offers(job_id: int, candidate_id: int, request: Request, engine: Store):
    access(request)
    return offer_documents.history(engine, job_id, candidate_id)


@router.post("/offer", status_code=201, dependencies=[Depends(same_origin)])
def upload(
    job_id: int, candidate_id: int, data: offer_documents.Upload, request: Request, engine: Store
):
    role = access(request)
    if request.headers.get("Idempotency-Key") != str(data.idempotency_key):
        raise AtsError("Offer upload request references must match.")
    return offer_documents.upload(
        engine, job_id, candidate_id, data, role, mou_documents.ready(request.app.state.settings)
    )


@router.post("/offer/{document_id}/remove", dependencies=[Depends(same_origin)])
def remove(
    job_id: int,
    candidate_id: int,
    document_id: UUID,
    data: offer_documents.Remove,
    request: Request,
    engine: Store,
):
    role = access(request)
    if request.headers.get("Idempotency-Key") != str(data.idempotency_key):
        raise AtsError("Offer removal request references must match.")
    return offer_documents.remove(engine, job_id, candidate_id, document_id, data, role)


@router.get("/offer/{document_id}/pdf")
def pdf(
    job_id: int,
    candidate_id: int,
    document_id: UUID,
    request: Request,
    engine: Store,
    download: bool = False,
):
    access(request)
    root = mou_documents.ready(request.app.state.settings)
    with engine.connect() as conn:
        row, blob = offer_documents.read(conn, root, job_id, candidate_id, document_id)
    from urllib.parse import quote

    return Response(
        blob,
        media_type="application/pdf",
        headers={
            "Cache-Control": "no-store",
            "Content-Disposition": ("attachment" if download else "inline")
            + "; filename*=UTF-8''"
            + quote(row["filename"], safe=""),
            "Content-Security-Policy": "sandbox",
            "X-Content-Type-Options": "nosniff",
        },
    )
