from datetime import datetime
from decimal import Decimal
from enum import Enum

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.common import InvoiceStatus


class DecisionAction(str, Enum):
    """What the reviewer decided. Which one is allowed depends on the status."""

    APPROVE_SHORT_PAY = "approve_short_pay"  # for overbilled invoices
    CONFIRM_MATCH = "confirm_match"          # for pending review invoices


class DecisionRequest(BaseModel):
    """What the reviewer sends from the Review page."""

    model_config = ConfigDict(str_strip_whitespace=True)

    action: DecisionAction
    call_note: str
    signed_off: bool = False
    dispute_email: str | None = None


class Decision(BaseModel):
    """A recorded decision. Once saved it never changes."""

    invoice_number: str = Field(min_length=1)
    action: DecisionAction
    call_note: str
    signed_off: bool
    dispute_email: str | None = None
    from_status: InvoiceStatus
    expected_amount: Decimal = Field(decimal_places=2)
    variance: Decimal = Field(decimal_places=2)
    decided_by: str = Field(min_length=1)
    decided_at: datetime