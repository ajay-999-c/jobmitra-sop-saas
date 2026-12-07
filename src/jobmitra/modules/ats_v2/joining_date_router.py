from datetime import date

from fastapi import APIRouter, Depends, Request

from jobmitra.core.workflow import same_origin

from . import joining_dates
from .common import AtsError
from .router import AtsRoute
from .unified_access import access
from .unified_router import Store

router = APIRouter(
    prefix="/jobs/{job_id}/candidates/{candidate_id}/joining-date", route_class=AtsRoute
)


@router.get("")
def preview(
    job_id: int, candidate_id: int, request: Request, engine: Store, proposed: date | None = None
):
    access(request)
    return joining_dates.preview(engine, job_id, candidate_id, proposed)


@router.patch("", dependencies=[Depends(same_origin)])
def correct(
    job_id: int, candidate_id: int, data: joining_dates.Correction, request: Request, engine: Store
):
    if request.headers.get("Idempotency-Key") != str(data.idempotency_key):
        raise AtsError("Joining-date request references must match.")
    return joining_dates.correct(engine, job_id, candidate_id, data, access(request))
