from decimal import Decimal
from pathlib import Path

from app.extraction.deals import extract_deals, is_hedged
from app.parsers.transcript import parse_transcript
from app.rules.matching import deal_is_applicable
from app.schemas.common import DealType

FIXTURES = Path(__file__).parent / "fixtures"


def deals_from(file_name: str, content: bytes | None = None):
    raw = content if content is not None else (FIXTURES / file_name).read_bytes()
    transcript = parse_transcript(raw, file_name)
    return extract_deals(transcript, raw.decode("utf-8-sig"))


def test_acme_call_gives_a_shortfall_and_a_credit():
    deals = deals_from("transcript_teams_PO-104.vtt")

    assert [d.deal_type for d in deals] == [DealType.SHORTFALL, DealType.CREDIT]
    assert deals[0].delivered_quantity == 90
    assert deals[1].amount == Decimal("50.00")
    assert all(d.po_number == "PO-104" for d in deals)


def test_acme_deals_are_firm_accepted_and_applicable():
    for deal in deals_from("transcript_teams_PO-104.vtt"):
        assert deal.supplier_firm
        assert deal.buyer_accepted
        assert deal.buyer_quote == "Agreed. 90 units plus the $50 credit works for us."
        assert deal.confidence >= 0.9
        assert deal_is_applicable(deal)


def test_acme_quotes_are_word_for_word():
    shortfall, credit = deals_from("transcript_teams_PO-104.vtt")

    assert shortfall.quote == "Sure. Quick heads-up, we only have 90 units of Widget A in stock."
    assert credit.quote == (
        "We'll ship 90 now and I can apply a $50 late-delivery credit on the invoice."
    )
    assert shortfall.supplier_speaker == "Tom (Acme Sales)"


def test_offsite_chat_is_not_a_deal():
    deals = deals_from("transcript_teams_PO-104.vtt")

    assert not any("offsite" in d.quote for d in deals)


def test_delta_probably_discount_is_found_but_not_applicable():
    (deal,) = deals_from("transcript_zoom_PO-120.vtt")

    assert deal.deal_type == DealType.PERCENT_DISCOUNT
    assert deal.percent == Decimal("3")
    assert deal.po_number == "PO-120"
    assert not deal.supplier_firm
    # "Sounds good. Please send the confirmation by email." is a yes, but a
    # soft one: it approves of the idea without committing to it. Reading it
    # as nothing at all was the older behaviour and lost half the real calls;
    # reading it as full agreement would settle an invoice on a pleasantry.
    # So it is an acceptance that costs confidence, and the deal still has to
    # go to a person.
    assert deal.buyer_accepted
    assert deal.buyer_quote.startswith("Sounds good")
    assert deal.confidence == 0.75
    assert not deal_is_applicable(deal)


def test_hedge_words_are_detected():
    assert is_hedged("Probably we can do a 3% discount")
    assert is_hedged("Let me check with finance")
    assert not is_hedged("We'll ship 90 now and I can apply a $50 credit")


def test_no_buyer_acceptance_makes_the_deal_unaccepted():
    raw = (FIXTURES / "transcript_teams_PO-104.vtt").read_bytes().replace(
        b"Agreed. 90 units plus the $50 credit works for us.",
        b"Let me think about it and come back to you.",
    )
    deals = deals_from("transcript_teams_PO-104.vtt", raw)

    assert all(not d.buyer_accepted for d in deals)
    assert all(not deal_is_applicable(d) for d in deals)