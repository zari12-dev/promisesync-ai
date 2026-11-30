from datetime import date
from decimal import Decimal

from pydantic import BaseModel, Field


class PurchaseOrder(BaseModel):
    """One row of the ERP export (po_export_ERP.csv)."""

    po_number: str = Field(min_length=1)
    vendor: str = Field(min_length=1)
    item: str = Field(min_length=1)
    quantity: int = Field(gt=0)
    unit_price: Decimal = Field(ge=0, decimal_places=2)
    total_amount: Decimal = Field(ge=0, decimal_places=2)
    status: str
    created_date: date