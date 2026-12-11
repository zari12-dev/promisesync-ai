"""Money taken off an invoice, said the way people actually say it.

The rule-based extractor used to know exactly three shapes: "$N credit",
"N% discount" and "only N units". A real supplier call recorded on 10 Dec
2026 offered "almost around $500 discount" and free shipping "which was
around $400", and the extractor found nothing at all — a silent miss, which
is the worst kind, because the page looks fine while the money walks.

A credit, a discount and waived carriage are one kind of deal here: a flat
sum off what is owed. The wording is kept verbatim in the quote, so the
person reviewing reads what was said rather than our label for it.
"""

from datetime import datetime, timezone
from decimal import Decimal

import pytest

from app.extraction.deals import (
    accepts,
    confidence_for,
    extract_deals,
    is_soft,
    offers_in,
)
from app.parsers.transcript import Transcript, TranscriptLine
from app.rules.matching import deal_is_applicable
from app.schemas.common import DealType, SourceType

WHEN = datetime(2026, 12, 10, 22, 32, tzinfo=timezone.utc)

# Word for word out of the real recording, cue 8.
REAL_OFFER = (
    "We've confirmed the order and we are giving you almost around $500 "
    "discount and also the shipping"
)


def amounts(text: str) -> list[Decimal]:
    return [
        value["amount"]
        for kind, value, _ in offers_in(text)
        if kind == DealType.CREDIT
    ]


# ---------- the shapes people say ----------

@pytest.mark.parametrize(
    "said, expected",
    [
        (REAL_OFFER, "500.00"),
        ("I can apply a $50 late-delivery credit on the invoice.", "50.00"),
        ("We'll give you a discount of $500 on this one.", "500.00"),
        ("I'll take $500 off the invoice.", "500.00"),
        ("Happy to knock $1,250.00 off the total.", "1250.00"),
        ("There is a $75 rebate on that line.", "75.00"),
        ("Shipping is free on this order, it was $400.", "400.00"),
        ("Freight comes free, normally $85.50.", "85.50"),
    ],
)
def test_a_flat_sum_off_is_found_however_it_is_worded(said, expected):
    assert amounts(said) == [Decimal(expected)]


@pytest.mark.parametrize(
    "said",
    [
        # No figure: free carriage that cannot be turned into money. A guess
        # here would be a number nobody said.
        "Shipping is free on this one.",
        "We'll waive the freight charge.",
        # Not an offer at all
        "There is no discount on the $500 item.",
        "I cannot offer a discount on the $500 line.",
        "We shipped it without a discount, the $500 stands.",
        # "Off" meaning something else entirely
        "He paid $500 off the books last year.",
        "The $500 came off the shelf yesterday.",
    ],
)
def test_wording_that_offers_nothing_produces_nothing(said):
    assert amounts(said) == []


def test_the_same_sum_matched_twice_is_one_offer_not_two():
    """Two patterns can see one sentence; the reviewer must not dismiss it twice."""
    found = offers_in("I'll take $500 off the invoice as a discount of $500.")
    assert len(found) == 1
    assert found[0][1] == {"amount": Decimal("500.00")}


def test_a_percentage_is_still_its_own_kind_of_deal():
    """A percentage applies to the order total; a flat sum does not."""
    (kind, value, _) = offers_in("Call it a 3% discount on this invoice.")[0]
    assert kind == DealType.PERCENT_DISCOUNT
    assert value == {"percent": Decimal("3")}


# ---------- saying yes ----------

@pytest.mark.parametrize(
    "said", ["Agreed, that works.", "Confirmed.", "That works for us.", "Will do."]
)
def test_a_firm_yes_is_read_as_one(said):
    assert accepts(said)
    assert not is_soft(said)


@pytest.mark.parametrize("said", ["Okay, thank you.", "That's fine.", "Sure.", "Sounds good."])
def test_a_soft_yes_is_still_a_yes_but_a_weak_one(said):
    assert accepts(said)
    assert is_soft(said)


@pytest.mark.parametrize(
    "said",
    [
        "Great. Also, can we move the team offsite to next Friday?",
        "Thanks for joining.",
        "Right, so what about the other order?",
    ],
)
def test_courtesy_is_not_consent(said):
    """These agree to nothing, and attaching them to an offer invents a deal."""
    assert not accepts(said)


@pytest.mark.parametrize(
    "said",
    [
        "No, that's not fine.",
        "We cannot agree to that.",
        "I disagree, that does not work for us.",
        "Let me think about it and come back to you.",
    ],
)
def test_a_no_is_never_read_as_a_yes(said):
    assert not accepts(said)


def test_disagreed_does_not_contain_agreement():
    """A substring test read 'disagree' as 'agree' and flipped a refusal."""
    assert not accepts("We disagreed about the credit.")


# ---------- what a soft yes costs ----------

def test_a_soft_yes_drops_the_deal_below_the_bar():
    """A pleasantry must never settle an invoice on its own."""
    firm_yes = TranscriptLine(start="00:00:01.000", speaker="B", side="buyer", text="Agreed.")
    soft_yes = TranscriptLine(
        start="00:00:02.000", speaker="B", side="buyer", text="Okay, thank you."
    )

    assert confidence_for(True, firm_yes, "$500 discount") == 0.95
    assert confidence_for(True, soft_yes, "$500 discount") == 0.85


# ---------- the real call, end to end ----------

def transcript_of(lines: list[tuple[str, str]]) -> Transcript:
    return Transcript(
        source=SourceType.ZOOM,
        source_file="meeting-2026-12-10-PO-104.vtt",
        po_number="PO-104",
        meeting_at=WHEN,
        lines=[
            TranscriptLine(start="00:00:0%d.000" % index, speaker=side, side=side, text=text)
            for index, (side, text) in enumerate(lines)
        ],
    )


def test_the_real_call_now_yields_the_discount_it_offered():
    said = [
        ("supplier", REAL_OFFER),
        ("buyer", "Agreed, that works for us."),
    ]
    raw = "\n".join(text for _, text in said)

    (deal,) = extract_deals(transcript_of(said), raw)

    assert deal.deal_type == DealType.CREDIT
    assert deal.amount == Decimal("500.00")
    assert deal.supplier_firm
    assert deal.buyer_accepted
    assert deal_is_applicable(deal)
    # The reviewer reads the supplier's own sentence, not our label for it
    assert "almost around $500" in deal.quote


def test_the_same_call_with_only_a_soft_yes_goes_to_a_person():
    said = [
        ("supplier", REAL_OFFER),
        ("buyer", "Okay, thank you."),
    ]
    raw = "\n".join(text for _, text in said)

    (deal,) = extract_deals(transcript_of(said), raw)

    assert deal.buyer_accepted
    assert deal.confidence == 0.85
    assert not deal_is_applicable(deal)


@pytest.mark.parametrize(
    "said",
    [
        "Can you measure the pallet before shipping?",   # "sure" inside "measure"
        "Send me the book of rates.",                    # "ok" inside "book"
        "Please define the delivery window.",            # "fine" inside "define"
    ],
)
def test_a_word_hiding_inside_another_word_is_not_a_yes(said):
    """Substring matching turns ordinary sentences into agreement.

    None of these say yes to anything, and all three contain an acceptance
    word as a fragment. The refusal guard cannot save us here: there is no
    refusal in them either.
    """
    assert not accepts(said)
