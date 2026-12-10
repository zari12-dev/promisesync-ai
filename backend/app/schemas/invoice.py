from datetime import date
from decimal import Decimal

from pydantic import BaseModel, Field


class InvoiceLine(BaseModel):
    """One line of the table on the supplier's PDF invoice."""

    description: str = Field(min_length=1)
    quantity: int = Field(gt=0)
    unit_price: Decimal = Field(ge=0, decimal_places=2)
    amount: Decimal = Field(ge=0, decimal_places=2)


class Invoice(BaseModel):
    """Everything read from one supplier PDF invoice.

    Most of it is optional, and deliberately so. Every accounting package
    lays an invoice out differently, and some PDFs are pictures with no
    text in them at all. A parser that demands a full set of fields throws
    away the invoices it understands least — which are exactly the ones a
    person most needs to see. So a field that could not be read is None,
    the gap is named in `missing`, and the matching rules refuse to judge
    an invoice with holes in it. Nothing is guessed to fill a blank.
    """

    invoice_number: str = Field(min_length=1)
    vendor: str = Field(min_length=1)
    # Optional on purpose. Plenty of real invoices carry no purchase order
    # number at all; that is a fact to show a reviewer, not a parse failure.
    po_number: str | None = None
    invoice_date: date | None = None
    due_date: date | None = None
    lines: list[InvoiceLine] = []
    subtotal: Decimal | None = Field(default=None, ge=0, decimal_places=2)
    tax: Decimal | None = Field(default=None, ge=0, decimal_places=2)
    # A credit note totals below zero. Refusing it would drop a real
    # supplier document out of the audit trail entirely, which is worse
    # than keeping it and putting it in front of a person.
    total_due: Decimal | None = Field(default=None, decimal_places=2)
    payment_terms: str | None = None
    source_file: str = Field(min_length=1)
    extraction_confidence: float = Field(ge=0, le=1)
    # Plain names for what could not be read, in the order a person would
    # look for them. Empty means the invoice was read in full.
    missing: list[str] = []