from decimal import Decimal

from pydantic import BaseModel

from app.schemas.common import InvoiceStatus, ReasonCode


class MatchResult(BaseModel):
    """What the matching rules decided for one invoice."""

    status: InvoiceStatus
    reason_code: ReasonCode | None = None
    expected_amount: Decimal | None = None
    variance: Decimal | None = None