"""Business rules for matching an invoice against its PO and agreed deals.

Every function here is pure: same input, same output, no database, no web.
"""

from decimal import ROUND_HALF_UP, Decimal

from app.schemas.common import DealType, InvoiceStatus, ReasonCode
from app.schemas.deal import Deal
from app.schemas.decision import DecisionAction
from app.schemas.invoice import Invoice
from app.schemas.match import MatchResult
from app.schemas.purchase_order import PurchaseOrder

CENT = Decimal("0.01")
TOLERANCE = Decimal("0.01")        # a difference up to 1 cent counts as zero
MIN_CONFIDENCE = 0.90              # below this, a person must check
SIGNOFF_AMOUNT = Decimal("5000.00")
MIN_CALL_NOTE = 10                 # characters, after trimming spaces


# ---------- Deals ----------

def deal_is_applicable(deal: Deal) -> bool:
    """A deal counts only if the supplier was firm, the buyer accepted,
    and extraction confidence is at least 90%."""
    return deal.supplier_firm and deal.buyer_accepted and deal.confidence >= MIN_CONFIDENCE


def deal_deduction(deal: Deal, po: PurchaseOrder) -> Decimal:
    """How much money this deal takes off the PO total."""
    if deal.deal_type == DealType.CREDIT:
        return deal.amount

    if deal.deal_type == DealType.PERCENT_DISCOUNT:
        raw = po.total_amount * deal.percent / Decimal(100)
        return raw.quantize(CENT, rounding=ROUND_HALF_UP)

    # SHORTFALL: units not delivered x unit price
    missing_units = max(po.quantity - deal.delivered_quantity, 0)
    return (po.unit_price * missing_units).quantize(CENT)


def expected_amount(po: PurchaseOrder, deals: list[Deal]) -> Decimal:
    """PO total minus applicable deals. Never below zero."""
    deductions = sum(
        (deal_deduction(d, po) for d in deals if deal_is_applicable(d)),
        start=Decimal("0.00"),
    )
    return max(po.total_amount - deductions, Decimal("0.00"))


def variance(invoiced: Decimal, expected: Decimal) -> Decimal:
    """Invoiced minus expected. Up to 1 cent either way counts as zero."""
    diff = invoiced - expected
    if abs(diff) <= TOLERANCE:
        return Decimal("0.00")
    return diff