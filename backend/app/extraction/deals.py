"""Rule-based deal finder: turns supplier lines in a transcript into Deals.

A deal is only created when the quote is found word for word in the
transcript. Whether it then counts (firm + accepted + confident) is decided
by app.rules.matching.deal_is_applicable.
"""

import re
from decimal import Decimal

from app.parsers.transcript import Transcript, TranscriptLine
from app.schemas.common import DealType
from app.schemas.deal import Deal

SHORTFALL = re.compile(r"\bonly (?:have |got )?(\d+) units?\b", re.IGNORECASE)
CREDIT = re.compile(r"\$([\d,]+(?:\.\d{2})?)[\w\s-]{0,30}?\bcredit\b", re.IGNORECASE)
PERCENT = re.compile(r"(\d+(?:\.\d+)?)\s*%\s*(?:discount|off)\b", re.IGNORECASE)

HEDGES = ["probably", "maybe", "might", "possibly", "perhaps", "let me check",
          "not sure", "i think", "could"]
ACCEPTS = ["agreed", "agree", "accepted", "approved", "works for us", "that works",
           "confirmed"]
ACCEPT_WINDOW = 3   # the buyer must accept within the next 3 lines

BASE_CONFIDENCE = 0.95


def is_hedged(text: str) -> bool:
    lower = text.lower()
    return any(re.search(rf"\b{re.escape(h)}\b", lower) for h in HEDGES)


def find_acceptance(lines: list[TranscriptLine], index: int) -> TranscriptLine | None:
    """First buyer line after this one, within the window, that accepts."""
    for line in lines[index + 1 : index + 1 + ACCEPT_WINDOW]:
        if line.side == "buyer" and any(a in line.text.lower() for a in ACCEPTS):
            return line
    return None


def offers_in(text: str) -> list[tuple[DealType, dict, str]]:
    """Every offer in one supplier line: (type, value, matched words)."""
    offers = []
    for m in SHORTFALL.finditer(text):
        offers.append((DealType.SHORTFALL, {"delivered_quantity": int(m.group(1))}, m.group(0)))
    for m in CREDIT.finditer(text):
        amount = Decimal(m.group(1).replace(",", "")).quantize(Decimal("0.01"))
        offers.append((DealType.CREDIT, {"amount": amount}, m.group(0)))
    for m in PERCENT.finditer(text):
        offers.append((DealType.PERCENT_DISCOUNT, {"percent": Decimal(m.group(1))}, m.group(0)))
    return offers


def confidence_for(firm: bool, acceptance: TranscriptLine | None, matched: str) -> float:
    """Rule score, not AI: firm offer, buyer accepted, buyer repeated the number."""
    score = BASE_CONFIDENCE
    if not firm:
        score -= 0.10
    if acceptance is None:
        score -= 0.05
    else:
        number = re.search(r"\d+", matched)
        if number and number.group(0) in acceptance.text:
            score += 0.03
    return round(score, 2)


def extract_deals(transcript: Transcript, raw_text: str) -> list[Deal]:
    if not transcript.ok or transcript.po_number is None:
        return []

    deals = []
    for i, line in enumerate(transcript.lines):
        if line.side != "supplier":
            continue
        # Word-for-word check: the quote must exist in the original file
        if line.text not in raw_text:
            continue

        for deal_type, value, matched in offers_in(line.text):
            firm = not is_hedged(line.text)
            acceptance = find_acceptance(transcript.lines, i)
            deals.append(
                Deal(
                    po_number=transcript.po_number,
                    source=transcript.source,
                    source_file=transcript.source_file,
                    meeting_at=transcript.meeting_at,
                    supplier_speaker=line.speaker,
                    quote=line.text,
                    deal_type=deal_type,
                    supplier_firm=firm,
                    buyer_accepted=acceptance is not None,
                    buyer_quote=acceptance.text if acceptance else None,
                    confidence=confidence_for(firm, acceptance, matched),
                    **value,
                )
            )
    return deals