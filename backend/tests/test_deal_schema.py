from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.schemas.common import DealType, SourceType
from app.schemas.deal import Deal

ACME = {
    "po_number": "PO-104",
    "source": "teams",
    "source_file": "transcript_teams_PO-104.vtt",
    "meeting_at": "2026-11-05T14:20:00",
    "supplier_speaker": "Tom (Acme Sales)",
    "supplier_firm": True,
    "buyer_accepted": True,
    "buyer_quote": "Agreed. 90 units plus the $50 credit works for us.",
    "confidence": 0.97,
}


def test_acme_shortfall_deal_is_valid():
    deal = Deal(
        **ACME,
        quote="Quick heads-up, we only have 90 units of Widget A in stock.",
        deal_type="shortfall",
        delivered_quantity=90,
    )

    assert deal.deal_type == DealType.SHORTFALL
    assert deal.source == SourceType.TEAMS
    assert deal.delivered_quantity == 90


def test_acme_credit_deal_is_valid():
    deal = Deal(
        **ACME,
        quote="We'll ship 90 now and I can apply a $50 late-delivery credit on the invoice.",
        deal_type="credit",
        amount="50.00",
    )

    assert deal.amount == Decimal("50.00")


def test_delta_hedged_discount_is_stored_but_not_firm():
    deal = Deal(
        po_number="PO-120",
        source="zoom",
        source_file="transcript_zoom_PO-120.vtt",
        meeting_at="2026-11-18T16:00:00",
        supplier_speaker="Supplier",
        quote="Probably we can do a 3% discount on this invoice, let me check with finance and confirm.",
        deal_type="percent_discount",
        percent="3",
        supplier_firm=False,
        buyer_accepted=False,
        confidence=0.84,
    )

    assert deal.percent == Decimal("3")
    assert deal.supplier_firm is False


def test_credit_deal_without_amount_is_rejected():
    with pytest.raises(ValidationError):
        Deal(**ACME, quote="I can apply a credit.", deal_type="credit")


def test_discount_above_100_percent_is_rejected():
    with pytest.raises(ValidationError):
        Deal(**ACME, quote="150% off!", deal_type="percent_discount", percent="150")