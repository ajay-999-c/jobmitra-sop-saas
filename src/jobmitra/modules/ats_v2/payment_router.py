from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request

from jobmitra.core.workflow import same_origin

from . import payments
from .common import AtsError
from .router import AtsRoute
from .unified_access import access
from .unified_router import Store

router = APIRouter(prefix="/payments", route_class=AtsRoute)


def actor(request, data, *, supervisor=False):
    role = access(request, supervisor=supervisor)
    if request.headers.get("Idempotency-Key") != str(data.idempotency_key):
        raise AtsError("Payment request references must match.")
    return role


@router.get("/{payer}")
def listing(
    payer: payments.Payer,
    filters: Annotated[payments.Filters, Query()],
    request: Request,
    engine: Store,
):
    access(request)
    return payments.listing(engine, payer, filters)


@router.post("/{payer}/placements/{link_id}/terms", dependencies=[Depends(same_origin)])
def configure(
    payer: payments.Payer, link_id: int, data: payments.Terms, request: Request, engine: Store
):
    return payments.configure(engine, link_id, payer, data, actor(request, data))


@router.get("/obligations/{obligation_id}/history")
def history(obligation_id: UUID, request: Request, engine: Store):
    access(request)
    return payments.history(engine, obligation_id)


@router.post("/obligations/{obligation_id}/receipts", dependencies=[Depends(same_origin)])
def receipt(obligation_id: UUID, data: payments.Receipt, request: Request, engine: Store):
    return payments.record_payment(engine, obligation_id, data, actor(request, data))


@router.post(
    "/obligations/{obligation_id}/transactions/{transaction_id}/reverse",
    dependencies=[Depends(same_origin)],
)
def reverse(
    obligation_id: UUID,
    transaction_id: UUID,
    data: payments.Reverse,
    request: Request,
    engine: Store,
):
    return payments.record_payment(
        engine,
        obligation_id,
        data,
        actor(request, data, supervisor=True),
        reverse_id=transaction_id,
    )
