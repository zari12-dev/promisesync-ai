from datetime import datetime
from decimal import Decimal

from sqlalchemy import DateTime, ForeignKey, Numeric, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base


class DecisionRecord(Base):
    """A reviewer's decision. One per invoice: resolved is final."""

    __tablename__ = "decisions"

    id: Mapped[int] = mapped_column(primary_key=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("organisations.id"), index=True)
    invoice_id: Mapped[int] = mapped_column(ForeignKey("invoices.id"), unique=True)
    action: Mapped[str] = mapped_column(String(30))
    call_note: Mapped[str] = mapped_column(Text)
    signed_off: Mapped[bool]
    dispute_email: Mapped[str | None] = mapped_column(Text)
    from_status: Mapped[str] = mapped_column(String(30))
    expected_amount: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    variance: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    decided_by: Mapped[str] = mapped_column(String(200))
    # Who really decided it. Nullable because decisions recorded before there
    # were user accounts only ever had the free-text name above.
    decided_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    decided_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    invoice: Mapped["InvoiceRecord"] = relationship(back_populates="decision")
    decided_by_user: Mapped["UserRecord | None"] = relationship()