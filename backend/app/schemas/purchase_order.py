from datetime import date
from decimal import Decimal

from pydantic import BaseModel, Field


class PurchaseOrderLine(BaseModel):
    """One line of a purchase order.

    The original ERP CSV export carries a single item per order, so for those
    there is one line. Orders pulled from QuickBooks or NetSuite can have many,
    and a deal about "90 units" cannot be priced without knowing which line it
    refers to — see app.rules.matching.deal_is_computable.
    """

    description: str = Field(min_length=1)
    quantity: int = Field(gt=0)
    unit_price: Decimal = Field(ge=0, decimal_places=2)
    amount: Decimal = Field(ge=0, decimal_places=2)


class PurchaseOrder(BaseModel):
    """One purchase order, however it arrived.

    `quantity` and `unit_price` describe the order as a whole, which is exact
    for a single-line order and a summary for an itemised one. `lines` holds
    the detail when the source provided it.
    """

    po_number: str = Field(min_length=1)
    vendor: str = Field(min_length=1)
    item: str = Field(min_length=1)
    quantity: int = Field(gt=0)
    unit_price: Decimal = Field(ge=0, decimal_places=2)
    total_amount: Decimal = Field(ge=0, decimal_places=2)
    status: str
    created_date: date
    lines: list[PurchaseOrderLine] = Field(default_factory=list)
