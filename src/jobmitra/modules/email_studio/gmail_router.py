"""Explicit Mac loopback or verified Windows Office LAN sending authorization."""

from fastapi import APIRouter, Depends, Query, Request

from jobmitra.core.local_v12 import loopback
from jobmitra.core.workflow import same_origin
from jobmitra.modules.ats_v2.common import AtsError
from jobmitra.modules.ats_v2.router import AtsRoute
from jobmitra.modules.ats_v2.unified_router import Store

from . import gmail_history as audit
from . import gmail_recipients
from . import gmail_service as gmail

router = APIRouter(prefix="/api/v12/gmail", route_class=AtsRoute)


def authorized_request(request: Request):
    settings = request.app.state.settings
    if not settings.gmail_enabled:
        raise AtsError("Gmail sending is disabled.", 403)
    try:
        gmail.validate_configuration(settings)
    except gmail.GmailError as error:
        raise AtsError(error.reason, 403) from None
    if settings.gmail_deployment == "windows_office":
        from jobmitra.core.office_lan import VERIFIED, OfficePolicy
        from jobmitra.core.remote_access import pilot_verified
        from jobmitra.modules.ats_v2.unified_access import access

        if pilot_verified(request.scope) and access(request) == "OPERATOR_TOKEN":
            return
        if not (
            getattr(request.state, VERIFIED, False)
            and OfficePolicy.from_settings(settings).allows(request.scope)
            and access(request) == "OFFICE_LAN"
        ):
            raise AtsError("Gmail requires verified direct Office LAN access.", 403)
        return
    server, client = request.scope.get("server"), request.scope.get("client")
    if not (
        server
        and client
        and loopback(server[0])
        and loopback(client[0])
        and loopback(request.url.hostname)
        and not any(h == "forwarded" or h.startswith("x-forwarded-") for h in request.headers)
    ):
        raise AtsError("Gmail sending requires direct loopback access on the authorized Mac.", 403)


@router.get("/status")
def status(request: Request):
    if not request.app.state.settings.gmail_enabled:
        return {"status": "Gmail Disabled", "enabled": False}
    try:
        gmail.validate_configuration(request.app.state.settings)
    except gmail.GmailError as error:
        return {"status": "Gmail Unavailable", "enabled": False, "detail": error.reason}
    authorized_request(request)
    return gmail.connection_status(request.app.state.settings)


@router.get("/context/{candidate_id}", dependencies=[Depends(authorized_request)])
def recipient_context(candidate_id: int, request: Request, engine: Store):
    with engine.connect() as conn:
        return audit.recipient_context(conn, request.app.state.settings, candidate_id)


@router.post("/send", dependencies=[Depends(authorized_request), Depends(same_origin)])
def send_email(data: audit.SendInput, request: Request, engine: Store):
    if request.headers.get("Idempotency-Key") != str(data.reference):
        raise AtsError("The send reference and Idempotency-Key must match.")
    try:
        return audit.dispatch(engine, request.app.state.settings, data)
    except gmail.GmailError as error:
        raise AtsError(error.reason, 422) from None


@router.get("/draft-context/{candidate_id}", dependencies=[Depends(authorized_request)])
def draft_context(
    candidate_id: int,
    request: Request,
    engine: Store,
    job_id: int | None = Query(default=None, ge=1),
):
    with engine.connect() as conn:
        return gmail_recipients.snapshot(conn, request.app.state.settings, candidate_id, job_id)


@router.post("/review", dependencies=[Depends(authorized_request), Depends(same_origin)])
def review(data: audit.SendInput, request: Request, engine: Store):
    try:
        return audit.review(engine, request.app.state.settings, data)
    except gmail.GmailError as error:
        raise AtsError(error.reason, 422) from None


@router.get("/history/{candidate_id}", dependencies=[Depends(authorized_request)])
def history(candidate_id: int, engine: Store):
    with engine.connect() as conn:
        return {"items": [audit.public(e) for e in audit.history(conn, candidate_id)]}
