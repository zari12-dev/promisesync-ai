from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    Date,
    DateTime,
    ForeignKey,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base


class InvoiceRecord(Base):
    """One supplier PDF invoice, with its latest match result."""

    __tablename__ = "invoices"
    __table_args__ = (
        # Scoped per organisation: two customers may both receive an INV-2281,
        # and the same PDF may legitimately exist in two different workspaces
        UniqueConstraint("org_id", "invoice_number", name="uq_invoice_org_number"),
        UniqueConstraint("org_id", "file_hash", name="uq_invoice_org_file"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("organisations.id"), index=True)
    invoice_number: Mapped[str] = mapped_column(String(50), index=True)
    vendor: Mapped[str] = mapped_column(String(200))
    po_number: Mapped[str | None] = mapped_column(String(50), index=True, nullable=True)
    # Nullable: a PDF that is a picture, or one laid out in a way the
    # parser does not know, still has to reach a reviewer. What could
    # not be read is listed in `missing` rather than invented.
    invoice_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    due_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    subtotal: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    tax: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    total_due: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    payment_terms: Mapped[str | None] = mapped_column(String(100))
    source_file: Mapped[str] = mapped_column(String(300))
    file_hash: Mapped[str] = mapped_column(String(64))
    extraction_confidence: Mapped[float]
    # Plain names for the fields that could not be read, newline separated.
    missing: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Latest result of the matching rules
    status: Mapped[str] = mapped_column(String(30), index=True)
    reason_code: Mapped[str | None] = mapped_column(String(30))
    expected_amount: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    variance: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    lines: Mapped[list["InvoiceLineRecord"]] = relationship(
        back_populates="invoice", cascade="all, delete-orphan"
    )
    decision: Mapped["DecisionRecord | None"] = relationship(back_populates="invoice")


class InvoiceLineRecord(Base):
    """One line of the table on the invoice."""

    __tablename__ = "invoice_lines"

    id: Mapped[int] = mapped_column(primary_key=True)
    invoice_id: Mapped[int] = mapped_column(ForeignKey("invoices.id", ondelete="CASCADE"))
    description: Mapped[str] = mapped_column(String(300))
    quantity: Mapped[int]
    unit_price: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2))

    invoice: Mapped["InvoiceRecord"] = relationship(back_populates="lines")