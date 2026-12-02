"""Purchase orders, deals and the audit trail — read-only lists."""

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import current_user
from app.api.errors import ERROR_RESPONSES
from app.core.database import get_session
from app.models.audit_event import AuditEventRecord
from app.models.deal import DealRecord
from app.models.purchase_order import PurchaseOrderRecord
from app.schemas.api import AuditEventOut, DealOut, PurchaseOrderOut
from app.services import mapping

router = APIRouter(responses=ERROR_RESPONSES, dependencies=[Depends(current_user)])


@router.get("/purchase-orders", response_model=list[PurchaseOrderOut], tags=["purchase orders"])
def list_purchase_orders(session: Session = Depends(get_session)) -> list[PurchaseOrderOut]:
    """Every purchase order read from an ERP export."""
    records = session.scalars(
        select(PurchaseOrderRecord).order_by(PurchaseOrderRecord.po_number)
    )
    return [mapping.po_out(r) for r in records]


@router.get("/deals", response_model=list[DealOut], tags=["deals"])
def list_deals(
    po_number: str | None = Query(default=None, description="Only deals for this PO"),
    session: Session = Depends(get_session),
) -> list[DealOut]:
    """Every deal found in a call transcript, with whether the rules count it."""
    statement = select(DealRecord).order_by(DealRecord.meeting_at, DealRecord.id)
    if po_number:
        statement = statement.where(DealRecord.po_number == po_number)

    records = list(session.scalars(statement))
    pos = {
        r.po_number: mapping.po_to_domain(r)
        for r in session.scalars(
            select(PurchaseOrderRecord).where(
                PurchaseOrderRecord.po_number.in_({d.po_number for d in records})
            )
        )
    } if records else {}

    return [mapping.deal_out(d, pos.get(d.po_number)) for d in records]


@router.get("/audit", response_model=list[AuditEventOut], tags=["audit"])
def list_audit_events(
    invoice_number: str | None = Query(default=None),
    event_type: str | None = Query(default=None),
    limit: int = Query(default=200, ge=1, le=1000),
    session: Session = Depends(get_session),
) -> list[AuditEventOut]:
    """The audit trail, newest first. Rows are only ever added."""
    statement = select(AuditEventRecord).order_by(
        AuditEventRecord.created_at.desc(), AuditEventRecord.id.desc()
    )
    if invoice_number:
        statement = statement.where(AuditEventRecord.invoice_number == invoice_number)
    if event_type:
        statement = statement.where(AuditEventRecord.event_type == event_type)

    records = session.scalars(statement.limit(limit))
    return [mapping.audit_out(r) for r in records]
