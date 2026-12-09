"""The figures on the dashboard."""

from decimal import Decimal

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import current_user
from app.core.database import get_session
from app.models.deal import DealRecord
from app.models.decision import DecisionRecord
from app.models.invoice import InvoiceRecord
from app.models.purchase_order import PurchaseOrderRecord
from app.models.user import UserRecord
from app.schemas.api import DashboardStats
from app.schemas.common import InvoiceStatus
from app.schemas.decision import DecisionAction

router = APIRouter(tags=["stats"], dependencies=[Depends(current_user)])

ZERO = Decimal("0.00")


def _money(value) -> Decimal:
    """Always two decimal places, so the UI never sees "0" where it wants "0.00"."""
    return Decimal(value or 0).quantize(ZERO)


@router.get("/stats", response_model=DashboardStats)
def dashboard_stats(
    session: Session = Depends(get_session),
    user: UserRecord = Depends(current_user),
) -> DashboardStats:
    """Counts and money totals for your organisation."""
    org = user.org_id
    counts = dict(
        session.execute(
            select(InvoiceRecord.status, func.count())
            .where(InvoiceRecord.org_id == org)
            .group_by(InvoiceRecord.status)
        ).all()
    )

    overbilled_amount = session.scalar(
        select(func.coalesce(func.sum(InvoiceRecord.variance), 0)).where(
            InvoiceRecord.org_id == org,
            InvoiceRecord.status == InvoiceStatus.OVERBILLED.value,
        )
    )
    total_billed = session.scalar(
        select(func.coalesce(func.sum(InvoiceRecord.total_due), 0)).where(
            InvoiceRecord.org_id == org
        )
    )
    recovered = session.scalar(
        select(func.coalesce(func.sum(DecisionRecord.variance), 0)).where(
            DecisionRecord.org_id == org,
            DecisionRecord.action == DecisionAction.APPROVE_SHORT_PAY.value,
        )
    )

    overbilled = counts.get(InvoiceStatus.OVERBILLED.value, 0)
    pending = counts.get(InvoiceStatus.PENDING_REVIEW.value, 0)

    return DashboardStats(
        total_invoices=sum(counts.values()),
        # Every status, zeros included, so the UI need not guess at a missing key
        by_status={s.value: counts.get(s.value, 0) for s in InvoiceStatus},
        overbilled=overbilled,
        pending_review=pending,
        verified=counts.get(InvoiceStatus.VERIFIED.value, 0),
        resolved=counts.get(InvoiceStatus.RESOLVED.value, 0),
        open_reviews=overbilled + pending,
        purchase_orders=session.scalar(
            select(func.count())
            .select_from(PurchaseOrderRecord)
            .where(PurchaseOrderRecord.org_id == org)
        )
        or 0,
        deals=session.scalar(
            select(func.count()).select_from(DealRecord).where(DealRecord.org_id == org)
        )
        or 0,
        total_billed=_money(total_billed),
        overbilled_amount=_money(overbilled_amount),
        recovered_amount=_money(recovered),
    )
