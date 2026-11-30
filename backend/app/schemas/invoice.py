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
    """Everything read from one supplier PDF invoice."""

    invoice_number: str = Field(min_length=1)
    vendor: str = Field(min_length=1)
    po_number: str = Field(min_length=1)
    invoice_date: date
    due_date: date
    lines: list[InvoiceLine] = Field(min_length=1)
    subtotal: Decimal = Field(ge=0, decimal_places=2)
    tax: Decimal = Field(ge=0, decimal_places=2)
    total_due: Decimal = Field(ge=0, decimal_places=2)
    payment_terms: str | None = None
    source_file: str = Field(min_length=1)
    extraction_confidence: float = Field(ge=0, le=1)