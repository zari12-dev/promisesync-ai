from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import Date, DateTime, ForeignKey, Numeric, String, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class PurchaseOrderRecord(Base):
    """One row of the ERP export, saved."""

    __tablename__ = "purchase_orders"
    __table_args__ = (
        # Two organisations may both have a PO-104; one organisation may not
        UniqueConstraint("org_id", "po_number", name="uq_po_org_number"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("organisations.id"), index=True)
    po_number: Mapped[str] = mapped_column(String(50), index=True)
    vendor: Mapped[str] = mapped_column(String(200))
    item: Mapped[str] = mapped_column(String(300))
    quantity: Mapped[int]
    unit_price: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    total_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    status: Mapped[str] = mapped_column(String(30))
    created_date: Mapped[date] = mapped_column(Date)
    uploaded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )