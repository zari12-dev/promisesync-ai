from enum import Enum

from pydantic import BaseModel


class InvoiceStatus(str, Enum):
    """Where an invoice stands in the review queue."""

    OVERBILLED = "overbilled"
    PENDING_REVIEW = "pending_review"
    VERIFIED = "verified"
    RESOLVED = "resolved"


class ReasonCode(str, Enum):
    """Why an invoice got its status. Checked in this order by the rules."""

    PO_NOT_FOUND = "PO_NOT_FOUND"
    OVERBILLED = "OVERBILLED"
    UNCONFIRMED_DEAL = "UNCONFIRMED_DEAL"
    LOW_CONFIDENCE = "LOW_CONFIDENCE"
    UNDERBILLED = "UNDERBILLED"
    AMBIGUOUS_DEAL = "AMBIGUOUS_DEAL"
    # A supplier document whose total is below zero: a credit note, not a
    # bill. It is a real document and belongs in the audit trail, but it
    # is not something to approve for payment.
    CREDIT_NOTE = "CREDIT_NOTE"
    # Part of the invoice could not be read at all. No verdict is
    # possible on figures that are not there, so a person types in
    # what the PDF says.
    INCOMPLETE_READ = "INCOMPLETE_READ"


class DealType(str, Enum):
    """The three kinds of deal found in the transcripts."""

    CREDIT = "credit"                      # "$50 late-delivery credit"
    SHORTFALL = "shortfall"                # "only 90 units" of 100
    PERCENT_DISCOUNT = "percent_discount"  # "3% discount"


class SourceType(str, Enum):
    """Where a deal was found."""

    TEAMS = "teams"
    ZOOM = "zoom"
    MEET = "meet"
    EMAIL = "email"


class ErrorResponse(BaseModel):
    """Every API error has this shape."""

    detail: str
    code: str