from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, Field, model_validator

from app.schemas.common import DealType, SourceType

# Which value each kind of deal must carry
REQUIRED_VALUE = {
    DealType.CREDIT: "amount",
    DealType.PERCENT_DISCOUNT: "percent",
    DealType.SHORTFALL: "delivered_quantity",
}


class Deal(BaseModel):
    """One promise found in a meeting transcript or email."""

    po_number: str = Field(min_length=1)
    source: SourceType
    source_file: str = Field(min_length=1)
    meeting_at: datetime
    supplier_speaker: str = Field(min_length=1)
    quote: str = Field(min_length=1)
    deal_type: DealType

    amount: Decimal | None = Field(default=None, gt=0, decimal_places=2)
    percent: Decimal | None = Field(default=None, gt=0, le=100)
    delivered_quantity: int | None = Field(default=None, ge=0)

    supplier_firm: bool
    buyer_accepted: bool
    buyer_quote: str | None = None
    confidence: float = Field(ge=0, le=1)

    @model_validator(mode="after")
    def check_value_for_deal_type(self):
        needed = REQUIRED_VALUE[self.deal_type]
        if getattr(self, needed) is None:
            raise ValueError(f"a {self.deal_type.value} deal needs '{needed}'")
        return self