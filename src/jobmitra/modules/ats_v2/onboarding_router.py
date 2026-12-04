from fastapi import APIRouter, Depends, Request

from jobmitra.core.workflow import same_origin

from . import onboarding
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
