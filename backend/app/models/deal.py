from datetime import datetime
from decimal import Decimal

from sqlalchemy import DateTime, ForeignKey, Numeric, String, Text, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class DealRecord(Base):
    """One promise found in a transcript, with its exact quote."""

    __tablename__ = "deals"
    __table_args__ = (
        # The same deal from the same file is never saved twice
        UniqueConstraint(
            "org_id", "source_file", "deal_type", "quote", name="uq_deal_org_source_type_quote"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("organisations.id"), index=True)
    po_number: Mapped[str] = mapped_column(String(50), index=True)
    source: Mapped[str] = mapped_column(String(20))
    source_file: Mapped[str] = mapped_column(String(300))
    meeting_at: Mapped[datetime] = mapped_column(DateTime)
    supplier_speaker: Mapped[str] = mapped_column(String(200))
    quote: Mapped[str] = mapped_column(Text)
    deal_type: Mapped[str] = mapped_column(String(30))

    amount: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    percent: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    delivered_quantity: Mapped[int | None]

    supplier_firm: Mapped[bool]
    buyer_accepted: Mapped[bool]
    buyer_quote: Mapped[str | None] = mapped_column(Text)
    confidence: Mapped[float]

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )