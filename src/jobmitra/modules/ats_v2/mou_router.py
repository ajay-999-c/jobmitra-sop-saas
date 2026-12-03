"""Selected-candidate contract workspace; no stage or joining-date mutations."""

import base64
import hashlib
import re
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, Response
from pydantic import BaseModel, ConfigDict, Field

from jobmitra.core.pages import templates
from jobmitra.core.workflow import same_origin

from . import mou_documents as documents
from . import mou_pdf
from .common import AtsError
from .router import AtsRoute
from .unified_access import access
from .unified_router import Store

router = APIRouter(prefix="/jobs/{job_id}/candidates/{candidate_id}/mou", route_class=AtsRoute)


class Preview(BaseModel):
    model_config = ConfigDict(extra="forbid")
    terms: documents.Terms
    expected_context: str = Field(pattern=r"^[a-f0-9]{64}$")


@router.get("/workspace", include_in_schema=False)
def workspace(job_id: int, candidate_id: int, request: Request, engine: Store):
    access(request)
    documents.context(engine, job_id, candidate_id)
    css = re.search(r"<style>(.*?)</style>", mou_pdf.source(), re.S)[1]
    style_hash = base64.b64encode(hashlib.sha256(css.encode("utf-8")).digest()).decode("ascii")
    return templates.TemplateResponse(
        request=request,
        name="v12/mou.html",
        context={"job_id": job_id, "candidate_id": candidate_id},
        headers={
            "Cache-Control": "no-store",
            "Content-Security-Policy": "default-src 'self'; script-src 'self'; "
            f"style-src 'self' 'sha256-{style_hash}'; img-src 'self' data:; "
            "frame-src 'self' blob:; object-src 'none'; base-uri 'none'; frame-ancestors 'self'",
        },
    )


@router.get("")
def history(job_id: int, candidate_id: int, request: Request, engine: Store):
    access(request)
    return documents.history(engine, job_id, candidate_id)


@router.get("/context")
def context(job_id: int, candidate_id: int, request: Request, engine: Store):
    access(request)
    documents.ready(request.app.state.settings)
    return documents.context(engine, job_id, candidate_id)


@router.post("/preview", dependencies=[Depends(same_origin)])
def preview(
    job_id: int,
    candidate_id: int,
    data: Preview,
    request: Request,
    engine: Store,
    pdf: bool = False,
):
    access(request)
    value = documents.preview(
        engine, job_id, candidate_id, data.terms, data.expected_context, pdf=pdf
    )
    if pdf:
        return Response(value, media_type="application/pdf", headers={"Cache-Control": "no-store"})
    return HTMLResponse(
        value,
        headers={
            "Cache-Control": "no-store",
            "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; "
            "img-src data:; sandbox",
        },
    )


@router.post("", status_code=201, dependencies=[Depends(same_origin)])
def generate(
    job_id: int, candidate_id: int, data: documents.Generate, request: Request, engine: Store
):
    role = access(request)
    root = documents.ready(request.app.state.settings)
    if request.headers.get("Idempotency-Key") != str(data.idempotency_key):
        raise AtsError("MoU request key must match Idempotency-Key.")
    return documents.generate(engine, job_id, candidate_id, data, role, root)


@router.get("/{document_id}/pdf")
def pdf(
    job_id: int,
    candidate_id: int,
    document_id: UUID,
    request: Request,
    engine: Store,
    download: bool = False,
):
    access(request)
    root = documents.ready(request.app.state.settings)
    with engine.connect() as conn:
        row, blob = documents.read(conn, root, job_id, candidate_id, document_id)
    return Response(
        blob,
        media_type="application/pdf",
        headers={
            "Cache-Control": "no-store",
            "Content-Disposition": ("attachment" if download else "inline")
            + f'; filename="{row["filename"]}"',
            "Content-Security-Policy": "sandbox",
            "X-Content-Type-Options": "nosniff",
        },
    )
