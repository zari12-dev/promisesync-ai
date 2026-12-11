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
PERCENT = re.compile(r"(\d+(?:\.\d+)?)\s*%\s*(?:discount|off)\b", re.IGNORECASE)

# A sum of money, however it is written: $500, $1,250.00, $ 50
MONEY = r"\$\s?([\d,]+(?:\.\d{2})?)"

# **Why these are all one kind of deal.** A credit, a discount and waived
# shipping are the same arithmetic: a flat sum comes off what is owed, which
# is exactly what `deal_deduction` does for DealType.CREDIT. Giving them
# separate types would mean a branch in the rules, the schema, the AI
# extractor and the UI, and a type that slipped past the rules branch would
# be priced as a *shortfall* — units times a unit price — which is a wrong
# number rather than no number. The spoken words are kept verbatim in the
# deal's quote, so the reviewer reads what was actually said.
REDUCTION = r"(?:credit|discount|rebate|refund|reduction)"

# "$50 late-delivery credit", "$500 discount"
AMOUNT_FIRST = re.compile(rf"{MONEY}[\w\s'-]{{0,30}}?\b{REDUCTION}\b", re.IGNORECASE)
# "a discount of $500", "credit of $50" — said the other way round
WORD_FIRST = re.compile(rf"\b{REDUCTION}\b[\w\s'-]{{0,20}}?{MONEY}", re.IGNORECASE)
# "$500 off", but only off something that is money owed. "Off" is far too
# common a word on its own: "paid $500 off the books" is not a discount.
AMOUNT_OFF = re.compile(
    rf"{MONEY}\s+off\b"
    r"(?:\s*[.,;!?]|\s+(?:the\s+|that\s+|this\s+|your\s+|our\s+)?"
    r"(?:invoice|order|bill|total|price|quote|amount|next\b)|$)",
    re.IGNORECASE,
)
# "shipping is free, it was $400". Only when the sum is said: free carriage
# with no figure cannot be turned into money, and a guess is worse than a gap.
FREE_CARRIAGE = re.compile(
    rf"\b(?:shipping|freight|delivery|postage|carriage)\b[\w\s,'-]{{0,40}}?\bfree\b"
    rf"[\w\s,'-]{{0,40}}?{MONEY}",
    re.IGNORECASE,
)

MONEY_OFF = (AMOUNT_FIRST, WORD_FIRST, AMOUNT_OFF, FREE_CARRIAGE)

HEDGES = ["probably", "maybe", "might", "possibly", "perhaps", "let me check",
          "not sure", "i think", "could"]

# **Two strengths of yes.** People in a real call do not say "I accept";
# they say "okay". But "okay" also means "I heard you", so taking it as
# agreement would settle an invoice on a grunt. Both count as an acceptance,
# and a soft one costs enough confidence to drop the deal below the bar in
# app/rules/matching.py, which sends it to a person instead.
FIRM_ACCEPTS = ["agreed", "agree", "accepted", "approved", "confirmed",
                "works for us", "that works", "will do"]
# Deliberately short. "Great", "thanks" and "right" are courtesy, not consent
# — "Great. Also, can we move the offsite to Friday?" agrees to nothing — and
# reading them as a yes attaches an acceptance to whatever was said before.
# "Sounds good" sits here rather than above: it approves of an idea without
# committing to it.
SOFT_ACCEPTS = ["okay", "ok", "fine", "sure", "perfect", "sounds good"]

# Said anywhere in the line, these turn a yes into a no. Bare "no" is left
# out: "no problem" and "no worries" are agreement, not refusal.
REFUSALS = ["not", "cannot", "can't", "won't", "wouldn't", "disagree",
            "decline", "unable", "never"]

ACCEPT_WINDOW = 3   # the buyer must accept within the next 3 lines

BASE_CONFIDENCE = 0.95
SOFT_ACCEPT_COST = 0.10


# "There is no discount on the $500 item" names a sum and a discount and
# offers neither. Read as an offer it becomes a deal the reviewer has to
# throw away, and a tool that cries wolf stops being read.
NO_OFFER = re.compile(
    r"\b(?:no|not|without|never|cannot|can't|unable)\b[\w\s'-]{0,15}$", re.IGNORECASE
)


def _denied(text: str, at: int) -> bool:
    """Whether the words just before this match call the offer off."""
    return bool(NO_OFFER.search(text[max(0, at - 30):at]))


def _says(text: str, words: list[str]) -> bool:
    """Whether any of these appear as whole words.

    Whole words, because a substring test reads "disagree" as "agree" and
    turns a refusal into an acceptance.
    """
    lower = text.lower()
    return any(re.search(rf"\b{re.escape(word)}\b", lower) for word in words)


def is_hedged(text: str) -> bool:
    return _says(text, HEDGES)


def accepts(text: str) -> bool:
    """Whether this buyer line agrees to what was just offered."""
    if _says(text, REFUSALS):
        return False
    return _says(text, FIRM_ACCEPTS) or _says(text, SOFT_ACCEPTS)


def is_soft(text: str) -> bool:
    """Agreement by a word that might only mean "I heard you"."""
    return _says(text, SOFT_ACCEPTS) and not _says(text, FIRM_ACCEPTS)


def find_acceptance(lines: list[TranscriptLine], index: int) -> TranscriptLine | None:
    """First buyer line after this one, within the window, that accepts."""
    for line in lines[index + 1 : index + 1 + ACCEPT_WINDOW]:
        if line.side == "buyer" and accepts(line.text):
            return line
    return None


def offers_in(text: str) -> list[tuple[DealType, dict, str]]:
    """Every offer in one supplier line: (type, value, matched words).

    The same sum found by two patterns is one offer, not two: a duplicate
    would be a second deal quoting the same sentence, which the reviewer
    would have to dismiss twice.
    """
    found: dict[tuple, tuple[DealType, dict, str]] = {}

    def keep(deal_type: DealType, value: dict, matched: str) -> None:
        key = (deal_type, tuple(sorted((k, str(v)) for k, v in value.items())))
        found.setdefault(key, (deal_type, value, matched))

    for m in SHORTFALL.finditer(text):
        keep(DealType.SHORTFALL, {"delivered_quantity": int(m.group(1))}, m.group(0))
    for pattern in MONEY_OFF:
        for m in pattern.finditer(text):
            if _denied(text, m.start()):
                continue
            amount = Decimal(m.group(1).replace(",", "")).quantize(Decimal("0.01"))
            keep(DealType.CREDIT, {"amount": amount}, m.group(0))
    for m in PERCENT.finditer(text):
        keep(DealType.PERCENT_DISCOUNT, {"percent": Decimal(m.group(1))}, m.group(0))

    return list(found.values())


def confidence_for(firm: bool, acceptance: TranscriptLine | None, matched: str) -> float:
    """Rule score, not AI: firm offer, buyer accepted, buyer repeated the number."""
    score = BASE_CONFIDENCE
    if not firm:
        score -= 0.10
    if acceptance is None:
        score -= 0.05
    else:
        if is_soft(acceptance.text):
            score -= SOFT_ACCEPT_COST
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