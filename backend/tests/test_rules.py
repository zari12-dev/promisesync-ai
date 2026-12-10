import csv
from decimal import Decimal
from pathlib import Path

import pytest

from app.rules.matching import (
    allowed_action,
    call_note_is_valid,
    deal_deduction,
    deal_is_applicable,
    expected_amount,
    match_invoice,
    needs_signoff,
    variance,
)
from app.schemas.common import InvoiceStatus, ReasonCode
from app.schemas.deal import Deal
from app.schemas.decision import DecisionAction
from app.schemas.invoice import Invoice
from app.schemas.purchase_order import PurchaseOrder

FIXTURES = Path(__file__).parent / "fixtures"


# ---------- Real data from the fixture files ----------

def load_pos() -> dict[str, PurchaseOrder]:
    with (FIXTURES / "po_export_ERP.csv").open(newline="", encoding="utf-8") as f:
        return {row["po_number"]: PurchaseOrder(**row) for row in csv.DictReader(f)}


POS = load_pos()


def invoice(number, vendor, po_number, date, line, total, confidence=0.97):
    """Build an invoice from the values printed on the PDF."""
    desc, qty, price = line
    return Invoice(
        invoice_number=number,
        vendor=vendor,
        po_number=po_number,
        invoice_date=date,
        due_date=date.replace("-11-", "-12-"),
        lines=[{"description": desc, "quantity": qty, "unit_price": price, "amount": total}],
        subtotal=total,
        tax="0.00",
        total_due=total,
        payment_terms="Net 30",
        source_file=f"invoice_{number}_{po_number}.pdf",
        extraction_confidence=confidence,
    )


INV_2281 = invoice("INV-2281", "Acme Wholesale Supply", "PO-104", "2026-11-10",
                   ("Widget A (Standard)", 100, "10.00"), "1000.00")
INV_2285 = invoice("INV-2285", "Brightline Packaging", "PO-111", "2026-11-12",
                   ("Corrugated Box Large", 420, "10.00"), "4200.00")
INV_2294 = invoice("INV-2294", "Delta Freight Co", "PO-120", "2026-11-18",
                   ("Freight services Q4 (1 lot)", 1, "1250.00"), "1250.00")

ACME_COMMON = dict(
    po_number="PO-104", source="teams", source_file="transcript_teams_PO-104.vtt",
    meeting_at="2026-11-05T14:20:00", supplier_speaker="Tom (Acme Sales)",
    supplier_firm=True, buyer_accepted=True,
    buyer_quote="Agreed. 90 units plus the $50 credit works for us.", confidence=0.97,
)
ACME_SHORTFALL = Deal(**ACME_COMMON, deal_type="shortfall", delivered_quantity=90,
                      quote="Quick heads-up, we only have 90 units of Widget A in stock.")
ACME_CREDIT = Deal(**ACME_COMMON, deal_type="credit", amount="50.00",
                   quote="We'll ship 90 now and I can apply a $50 late-delivery credit on the invoice.")
DELTA_DISCOUNT = Deal(
    po_number="PO-120", source="zoom", source_file="transcript_zoom_PO-120.vtt",
    meeting_at="2026-11-18T16:00:00", supplier_speaker="Supplier",
    quote="Probably we can do a 3% discount on this invoice, let me check with finance and confirm.",
    deal_type="percent_discount", percent="3",
    supplier_firm=False, buyer_accepted=False, confidence=0.84,
)


# ---------- Deals ----------

def test_acme_deals_are_applicable():
    assert deal_is_applicable(ACME_SHORTFALL)
    assert deal_is_applicable(ACME_CREDIT)


def test_delta_probably_deal_is_not_applicable():
    assert not deal_is_applicable(DELTA_DISCOUNT)


def test_low_confidence_deal_is_not_applicable():
    unsure = ACME_CREDIT.model_copy(update={"confidence": 0.89})
    assert not deal_is_applicable(unsure)


def test_shortfall_deduction_is_missing_units_times_price():
    assert deal_deduction(ACME_SHORTFALL, POS["PO-104"]) == Decimal("100.00")


def test_credit_deduction_is_the_credit_amount():
    assert deal_deduction(ACME_CREDIT, POS["PO-104"]) == Decimal("50.00")


def test_percent_deduction_is_rounded_to_cents():
    assert deal_deduction(DELTA_DISCOUNT, POS["PO-120"]) == Decimal("37.50")


def test_acme_expected_amount_is_850():
    assert expected_amount(POS["PO-104"], [ACME_SHORTFALL, ACME_CREDIT]) == Decimal("850.00")


def test_unapplicable_deal_does_not_reduce_expected():
    assert expected_amount(POS["PO-120"], [DELTA_DISCOUNT]) == Decimal("1250.00")


def test_expected_amount_never_goes_below_zero():
    huge = ACME_CREDIT.model_copy(update={"amount": Decimal("5000.00")})
    assert expected_amount(POS["PO-104"], [huge]) == Decimal("0.00")


# ---------- Variance ----------

def test_one_cent_difference_counts_as_zero():
    assert variance(Decimal("1000.01"), Decimal("1000.00")) == Decimal("0.00")
    assert variance(Decimal("999.99"), Decimal("1000.00")) == Decimal("0.00")


def test_two_cent_difference_is_kept():
    assert variance(Decimal("1000.02"), Decimal("1000.00")) == Decimal("0.02")


# ---------- Status: the three real invoices ----------

def test_inv_2281_acme_is_overbilled_by_150():
    result = match_invoice(INV_2281, POS["PO-104"], [ACME_SHORTFALL, ACME_CREDIT])

    assert result.status == InvoiceStatus.OVERBILLED
    assert result.reason_code == ReasonCode.OVERBILLED
    assert result.expected_amount == Decimal("850.00")
    assert result.variance == Decimal("150.00")


def test_inv_2285_brightline_is_verified():
    result = match_invoice(INV_2285, POS["PO-111"], [])

    assert result.status == InvoiceStatus.VERIFIED
    assert result.reason_code is None
    assert result.variance == Decimal("0.00")


def test_inv_2294_delta_is_pending_unconfirmed_deal():
    result = match_invoice(INV_2294, POS["PO-120"], [DELTA_DISCOUNT])

    assert result.status == InvoiceStatus.PENDING_REVIEW
    assert result.reason_code == ReasonCode.UNCONFIRMED_DEAL
    assert result.expected_amount == Decimal("1250.00")


# ---------- Status: the other rules, using copies of the real invoices ----------

def test_missing_po_is_pending_po_not_found():
    result = match_invoice(INV_2285, None, [])

    assert result.status == InvoiceStatus.PENDING_REVIEW
    assert result.reason_code == ReasonCode.PO_NOT_FOUND


def test_low_confidence_pdf_is_pending():
    blurry = INV_2285.model_copy(update={"extraction_confidence": 0.85})
    result = match_invoice(blurry, POS["PO-111"], [])

    assert result.reason_code == ReasonCode.LOW_CONFIDENCE


def test_billing_less_than_agreed_is_underbilled():
    cheaper = INV_2285.model_copy(update={"total_due": Decimal("4100.00")})
    result = match_invoice(cheaper, POS["PO-111"], [])

    assert result.status == InvoiceStatus.PENDING_REVIEW
    assert result.reason_code == ReasonCode.UNDERBILLED
    assert result.variance == Decimal("-100.00")


def test_overbilled_wins_over_unconfirmed_deal():
    higher = INV_2294.model_copy(update={"total_due": Decimal("1300.00")})
    result = match_invoice(higher, POS["PO-120"], [DELTA_DISCOUNT])

    assert result.reason_code == ReasonCode.OVERBILLED


# ---------- Decisions ----------

def test_signoff_needed_above_5000():
    big = INV_2285.model_copy(update={"total_due": Decimal("5000.01")})
    assert needs_signoff(big)


def test_signoff_not_needed_at_exactly_5000_with_good_confidence():
    exact = INV_2285.model_copy(update={"total_due": Decimal("5000.00")})
    assert not needs_signoff(exact)


def test_signoff_needed_below_90_percent_confidence():
    blurry = INV_2285.model_copy(update={"extraction_confidence": 0.85})
    assert needs_signoff(blurry)


@pytest.mark.parametrize(
    "note, ok",
    [
        ("Tom confirmed 90 units and the $50 credit.", True),
        ("0123456789", True),
        ("too short", False),
        ("     ok        ", False),
    ],
)
def test_call_note_needs_10_characters_after_trimming(note, ok):
    assert call_note_is_valid(note) is ok


def test_allowed_action_per_status():
    assert allowed_action(InvoiceStatus.OVERBILLED) == DecisionAction.APPROVE_SHORT_PAY
    assert allowed_action(InvoiceStatus.PENDING_REVIEW) == DecisionAction.CONFIRM_MATCH
    assert allowed_action(InvoiceStatus.VERIFIED) is None
    assert allowed_action(InvoiceStatus.RESOLVED) is None

# ---------- a document that owes money the other way ----------

CREDIT_NOTE = invoice(
    "CN-9001", "Acme Wholesale Supply", "PO-104", "2026-11-10",
    ("Widget A (Standard)", 100, "10.00"), "1000.00",
)
CREDIT_NOTE = CREDIT_NOTE.model_copy(update={"total_due": Decimal("-500.00")})


def test_a_credit_note_never_reaches_verified():
    """A total below zero reads to the variance rules as billing far less
    than agreed, which ends at "verified" — approving a document that owes
    money in the other direction. It has to be a person's call instead."""
    result = match_invoice(CREDIT_NOTE, POS["PO-104"], [])

    assert result.status == InvoiceStatus.PENDING_REVIEW
    assert result.reason_code == ReasonCode.CREDIT_NOTE


def test_a_credit_note_is_judged_before_the_missing_po_rule():
    """With no order to check it against it is a credit note first: telling
    a reviewer "no purchase order" sends them looking for the wrong thing."""
    result = match_invoice(CREDIT_NOTE, None, [])

    assert result.reason_code == ReasonCode.CREDIT_NOTE


def test_a_nil_invoice_is_a_bill_not_a_credit_note():
    """Zero is not below zero, and a nil invoice is still an invoice."""
    nil = INV_2281.model_copy(update={"total_due": Decimal("0.00")})

    result = match_invoice(nil, POS["PO-104"], [])

    assert result.reason_code != ReasonCode.CREDIT_NOTE


# ---------- an invoice with holes in it gets no verdict ----------

def test_an_invoice_with_a_gap_is_never_judged():
    """Every rule below reasons about figures. Comparing a total that was
    never read against a purchase order does not give a cautious answer —
    it gives a confident wrong one."""
    partial = INV_2281.model_copy(update={"missing": ["total due"], "total_due": None})

    result = match_invoice(partial, POS["PO-104"], [])

    assert result.status == InvoiceStatus.PENDING_REVIEW
    assert result.reason_code == ReasonCode.INCOMPLETE_READ


def test_a_gap_outranks_even_the_credit_note_rule():
    """A total below zero that was itself only half read says nothing."""
    partial = INV_2281.model_copy(
        update={"missing": ["line items"], "total_due": Decimal("-5.00")}
    )

    assert match_invoice(partial, POS["PO-104"], []).reason_code == ReasonCode.INCOMPLETE_READ


def test_an_unread_total_always_needs_signoff():
    """An unknown amount could be any amount. Treating it as small is how
    a large one gets approved without anybody looking at it."""
    partial = INV_2281.model_copy(update={"missing": ["total due"], "total_due": None})

    assert needs_signoff(partial) is True


def test_a_whole_invoice_is_still_judged_normally():
    """The gap rule must not swallow the ordinary path."""
    result = match_invoice(INV_2281, POS["PO-104"], [])

    assert result.reason_code != ReasonCode.INCOMPLETE_READ
