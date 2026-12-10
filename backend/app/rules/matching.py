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


class AmbiguousDeal(ValueError):
    """This deal cannot be priced against this order without guessing."""


def deal_is_computable(deal: Deal, po: PurchaseOrder) -> bool:
    """Whether this deal can be turned into an exact amount.

    A shortfall is priced as the missing units times a unit price. On an order
    with one line that is exact. On an itemised order the supplier said "only
    90 units" without saying of what, and the lines have different prices, so
    any figure we produced would be a guess. Credits are a flat amount and
    percentage discounts apply to the order total, so both stay exact.
    """
    if deal.deal_type != DealType.SHORTFALL:
        return True
    return len(po.lines) <= 1


def deal_deduction(deal: Deal, po: PurchaseOrder) -> Decimal:
    """How much money this deal takes off the PO total.

    Raises AmbiguousDeal rather than returning a figure it cannot stand behind.
    """
    if deal.deal_type == DealType.CREDIT:
        return deal.amount

    if deal.deal_type == DealType.PERCENT_DISCOUNT:
        raw = po.total_amount * deal.percent / Decimal(100)
        return raw.quantize(CENT, rounding=ROUND_HALF_UP)

    # SHORTFALL: units not delivered x unit price
    if not deal_is_computable(deal, po):
        raise AmbiguousDeal(
            f"{po.po_number} has {len(po.lines)} lines, so a shortfall of "
            f"{deal.delivered_quantity} units cannot be priced without knowing "
            "which line it refers to."
        )

    line = po.lines[0] if po.lines else None
    ordered = line.quantity if line else po.quantity
    unit_price = line.unit_price if line else po.unit_price

    missing_units = max(ordered - deal.delivered_quantity, 0)
    return (unit_price * missing_units).quantize(CENT)


def ambiguous_deals(po: PurchaseOrder, deals: list[Deal]) -> list[Deal]:
    """Applicable deals that cannot be priced against this order."""
    return [
        d for d in deals if deal_is_applicable(d) and not deal_is_computable(d, po)
    ]


def expected_amount(po: PurchaseOrder, deals: list[Deal]) -> Decimal:
    """PO total minus applicable deals. Never below zero.

    Only counts deals that can be priced exactly; callers must check
    `ambiguous_deals` first, because an expected amount that silently skipped
    a real deduction would read as a confident figure while being wrong.
    """
    deductions = sum(
        (
            deal_deduction(d, po)
            for d in deals
            if deal_is_applicable(d) and deal_is_computable(d, po)
        ),
        start=Decimal("0.00"),
    )
    return max(po.total_amount - deductions, Decimal("0.00"))


def variance(invoiced: Decimal, expected: Decimal) -> Decimal:
    """Invoiced minus expected. Up to 1 cent either way counts as zero."""
    diff = invoiced - expected
    if abs(diff) <= TOLERANCE:
        return Decimal("0.00")
    return diff



# ---------- Status ----------

def match_invoice(
    invoice: Invoice, po: PurchaseOrder | None, deals: list[Deal]
) -> MatchResult:
    """Give the invoice a status. The first rule that matches wins."""
    # 0a. Part of the invoice could not be read.
    # This is first of all, because every rule below reasons about figures.
    # Comparing a total that was never read against a purchase order does
    # not produce a cautious answer — it produces a confident wrong one.
    if invoice.missing or invoice.total_due is None:
        return MatchResult(
            status=InvoiceStatus.PENDING_REVIEW, reason_code=ReasonCode.INCOMPLETE_READ
        )

    # 0b. A total below zero is a credit note, not a bill.
    # This comes before everything, the PO rule included. The variance rules
    # below read a negative total as billing far less than agreed, which
    # leads to "verified" — approving money owed the other way. A credit
    # note is a real document and is kept, but a person decides what it is.
    if invoice.total_due < 0:
        return MatchResult(
            status=InvoiceStatus.PENDING_REVIEW, reason_code=ReasonCode.CREDIT_NOTE
        )

    # 1. No PO found
    if po is None:
        return MatchResult(
            status=InvoiceStatus.PENDING_REVIEW, reason_code=ReasonCode.PO_NOT_FOUND
        )

    # 2. A deal that cannot be priced without guessing.
    # This has to come before the variance rules: with an uncountable deduction
    # the expected amount is unknown, so "overbilled" could not be trusted.
    if ambiguous_deals(po, deals):
        return MatchResult(
            status=InvoiceStatus.PENDING_REVIEW, reason_code=ReasonCode.AMBIGUOUS_DEAL
        )

    expected = expected_amount(po, deals)
    diff = variance(invoice.total_due, expected)

    def result(status, code=None):
        return MatchResult(
            status=status, reason_code=code, expected_amount=expected, variance=diff
        )

    # 3. Billed more than agreed
    if diff > 0:
        return result(InvoiceStatus.OVERBILLED, ReasonCode.OVERBILLED)

    # 4. A deal exists but was not confirmed by both sides
    if any(not deal_is_applicable(d) for d in deals):
        return result(InvoiceStatus.PENDING_REVIEW, ReasonCode.UNCONFIRMED_DEAL)

    # 5. The PDF was not read clearly enough
    if invoice.extraction_confidence < MIN_CONFIDENCE:
        return result(InvoiceStatus.PENDING_REVIEW, ReasonCode.LOW_CONFIDENCE)

    # 6. Billed less than agreed
    if diff < 0:
        return result(InvoiceStatus.PENDING_REVIEW, ReasonCode.UNDERBILLED)

    # 7. Everything matches
    return result(InvoiceStatus.VERIFIED)



# ---------- Decisions ----------

def needs_signoff(invoice: Invoice) -> bool:
    """A person must tick sign-off above $5,000 or below 90% confidence.

    A total that could not be read counts as needing sign-off. It might be
    any amount at all, and treating an unknown as if it were small is how
    a large one gets approved without anybody looking.
    """
    if invoice.total_due is None:
        return True
    return invoice.total_due > SIGNOFF_AMOUNT or invoice.extraction_confidence < MIN_CONFIDENCE


def call_note_is_valid(note: str) -> bool:
    """At least 10 characters after trimming spaces."""
    return len(note.strip()) >= MIN_CALL_NOTE


def allowed_action(status: InvoiceStatus) -> DecisionAction | None:
    """Which decision a status allows. Verified and resolved need none."""
    if status == InvoiceStatus.OVERBILLED:
        return DecisionAction.APPROVE_SHORT_PAY
    if status == InvoiceStatus.PENDING_REVIEW:
        return DecisionAction.CONFIRM_MATCH
    return None