"""Finding deals a regular expression cannot see.

`extraction/deals.py` catches "we'll give you a $150 credit" and misses
"we'll knock a hundred and fifty off the next one" — the same promise, worded
differently. This module reads the transcript with a language model instead.

Three rules hold this together, and none of them is optional:

**The model proposes. It never decides.** Every proposal is checked against
the transcript before it becomes a Deal, and then goes through the same
matching rules as a regex deal. A model that could quietly approve an invoice
would destroy the only thing this product sells.

**A quote must be in the transcript word for word.** The rule-based extractor
already works this way, and it is the defence against invention: a model that
paraphrases, embellishes or imagines a promise fails the check and its
proposal is dropped. The model chooses *which* lines matter; it does not get
to write them.

That check is made twice, against the parsed lines and against the original
file. With today's parsers the first subsumes the second, because every line
they produce is already verbatim in the file. The second is there for a
parser that normalises — trimming, re-casing, collapsing whitespace — whose
lines would no longer be in the file, and through which a model could
otherwise be believed about words nobody said.

**AI proposals stay under the auto-apply threshold.** `AI_CONFIDENCE_CEILING`
defaults just below `rules.matching.MIN_CONFIDENCE`, so a deal found this way
always reaches a human. Raise it only with evidence, and know what you are
buying: above the threshold, these feed invoice verdicts unseen.

Backends are pluggable the same way email is — `AI_BACKEND` picks one, and
`none` (the default) means the regex extractor runs alone, as it does today.
"""

import json
import logging
from decimal import Decimal, InvalidOperation

import httpx

from app.core.config import settings
from app.parsers.transcript import Transcript
from app.schemas.common import DealType
from app.schemas.deal import Deal

logger = logging.getLogger("promisesync.ai")

REQUEST_TIMEOUT = 60.0
GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"

# Just below rules.matching.MIN_CONFIDENCE (0.90), so a proposal from a model
# never applies itself to an invoice. This is the safety interlock; changing
# it is a decision about money, not a tuning knob.
AI_CONFIDENCE_CEILING = 0.89

SYSTEM = """\
You read transcripts of calls between a buyer and a supplier, and find \
promises the supplier made about money or quantity.

There are exactly three kinds:
- credit: the supplier offers money back or off, e.g. "we'll credit you $150"
- percent_discount: a percentage off, e.g. "call it 5% off the next one"
- shortfall: fewer units delivered than ordered, e.g. "only 90 went out"

Rules you must follow:
1. `quote` must be copied EXACTLY from one supplier line, character for \
character. Do not fix spelling, trim, rephrase or join lines. A quote that \
does not appear verbatim in the transcript is discarded and your work is \
wasted.
2. Only supplier lines. Never quote the buyer as the promise.
3. supplier_firm is false if the supplier hedged — "maybe", "I think", "let \
me check", "probably", "we could".
4. buyer_accepted is true only if the buyer clearly agreed afterwards. If so, \
`buyer_quote` is that buyer line, again copied exactly.
5. Report only what was actually promised. If the call contains no promise, \
return an empty list. An empty list is a correct and useful answer.
6. Give the value in the field its kind requires: amount for credit, percent \
for percent_discount, delivered_quantity for shortfall.
"""

SCHEMA = {
    "type": "object",
    "properties": {
        "deals": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "quote": {
                        "type": "string",
                        "description": "The supplier's line, copied exactly.",
                    },
                    "deal_type": {
                        "type": "string",
                        "enum": ["credit", "percent_discount", "shortfall"],
                    },
                    "amount": {
                        "type": "number",
                        "description": "Money off, for a credit.",
                    },
                    "percent": {
                        "type": "number",
                        "description": "Percentage off, for a percent_discount.",
                    },
                    "delivered_quantity": {
                        "type": "integer",
                        "description": "Units actually delivered, for a shortfall.",
                    },
                    "supplier_firm": {"type": "boolean"},
                    "buyer_accepted": {"type": "boolean"},
                    "buyer_quote": {
                        "type": "string",
                        "description": "The buyer's agreement, copied exactly.",
                    },
                },
                "required": [
                    "quote",
                    "deal_type",
                    "supplier_firm",
                    "buyer_accepted",
                ],
            },
        }
    },
    "required": ["deals"],
}


class AIError(RuntimeError):
    """The model could not be asked, or did not answer usefully."""


def backend_name() -> str:
    return (settings.ai_backend or "none").strip().lower()


def is_enabled() -> bool:
    """Whether a model would actually be asked."""
    return backend_name() != "none"


# ---------- asking the model ----------

def _transcript_for_prompt(transcript: Transcript) -> str:
    return "\n".join(
        f"[{line.side}] {line.speaker}: {line.text}" for line in transcript.lines
    )


def _gemini(prompt: str, client: httpx.Client | None) -> str:
    if not settings.gemini_api_key:
        raise AIError("GEMINI_API_KEY is not set, so the model cannot be asked.")

    url = GEMINI_URL.format(model=settings.gemini_model)
    owned = client is None
    client = client or httpx.Client(timeout=REQUEST_TIMEOUT)
    try:
        response = client.post(
            url,
            headers={"x-goog-api-key": settings.gemini_api_key},
            json={
                "contents": [{"parts": [{"text": prompt}]}],
                "systemInstruction": {"parts": [{"text": SYSTEM}]},
                "generationConfig": {
                    "responseMimeType": "application/json",
                    "responseJsonSchema": SCHEMA,
                },
            },
        )
    except httpx.HTTPError as error:
        raise AIError(f"Could not reach Gemini: {error}") from error
    finally:
        if owned:
            client.close()

    if response.status_code >= 300:
        raise AIError(
            f"Gemini refused the request ({response.status_code}). Check the API "
            f"key and that AI_MODEL={settings.gemini_model!r} is a model your key "
            "can use."
        )

    try:
        return response.json()["candidates"][0]["content"]["parts"][0]["text"]
    except (KeyError, IndexError, ValueError) as error:
        raise AIError(f"Gemini answered in a shape this build does not know: {error}")


def _anthropic(prompt: str) -> str:
    if not settings.anthropic_api_key:
        raise AIError("ANTHROPIC_API_KEY is not set, so the model cannot be asked.")
    try:
        import anthropic
    except ImportError as error:  # pragma: no cover - depends on the install
        raise AIError(
            "AI_BACKEND=anthropic needs the 'anthropic' package installed."
        ) from error

    client = anthropic.Anthropic(
        api_key=settings.anthropic_api_key, timeout=REQUEST_TIMEOUT
    )
    try:
        message = client.messages.create(
            model=settings.anthropic_model,
            max_tokens=4096,
            system=SYSTEM,
            messages=[{"role": "user", "content": prompt}],
            output_config={
                "format": {
                    "type": "json_schema",
                    "schema": SCHEMA,
                }
            },
        )
    except Exception as error:  # the SDK raises its own family
        raise AIError(f"Claude refused the request: {error}") from error

    return "".join(
        block.text for block in message.content if getattr(block, "type", "") == "text"
    )


def _ask(prompt: str, client: httpx.Client | None) -> list[dict]:
    backend = backend_name()
    if backend == "gemini":
        answer = _gemini(prompt, client)
    elif backend == "anthropic":
        answer = _anthropic(prompt)
    else:
        raise AIError(
            f"AI_BACKEND={backend!r} is not one this build knows "
            "(none, gemini or anthropic)."
        )

    try:
        parsed = json.loads(answer)
    except json.JSONDecodeError as error:
        raise AIError(f"The model did not return JSON: {error}") from error

    proposals = parsed.get("deals") if isinstance(parsed, dict) else None
    if not isinstance(proposals, list):
        raise AIError("The model's answer had no 'deals' list.")
    return [p for p in proposals if isinstance(p, dict)]


# ---------- checking what it said ----------

VALUE_FIELD = {
    DealType.CREDIT: "amount",
    DealType.PERCENT_DISCOUNT: "percent",
    DealType.SHORTFALL: "delivered_quantity",
}


def _as_deal(
    proposal: dict, transcript: Transcript, raw_text: str, ceiling: float
) -> Deal | None:
    """Turn one proposal into a Deal, or drop it.

    Every reason to drop is a reason not to trust the proposal, so this is
    deliberately unforgiving: a near-miss quote is an invented quote.
    """
    quote = proposal.get("quote")
    if not isinstance(quote, str) or not quote.strip():
        return None

    # The guard that matters: the model may choose lines, not write them.
    if quote not in raw_text:
        logger.warning("dropped a proposal whose quote is not in the transcript")
        return None

    line = next(
        (l for l in transcript.lines if l.text == quote and l.side == "supplier"),
        None,
    )
    if line is None:
        logger.warning("dropped a proposal that was not a supplier line")
        return None

    try:
        deal_type = DealType(proposal.get("deal_type"))
    except ValueError:
        return None

    field = VALUE_FIELD[deal_type]
    raw_value = proposal.get(field)
    if raw_value is None:
        logger.warning("dropped a %s proposal with no %s", deal_type.value, field)
        return None

    try:
        if field == "delivered_quantity":
            value = int(raw_value)
        else:
            value = Decimal(str(raw_value)).quantize(Decimal("0.01"))
    except (TypeError, ValueError, InvalidOperation):
        return None

    buyer_quote = proposal.get("buyer_quote")
    if not isinstance(buyer_quote, str) or buyer_quote not in raw_text:
        # An agreement that is not in the transcript did not happen.
        buyer_quote = None

    accepted = bool(proposal.get("buyer_accepted")) and buyer_quote is not None

    try:
        return Deal(
            po_number=transcript.po_number,
            source=transcript.source,
            source_file=transcript.source_file,
            meeting_at=transcript.meeting_at,
            supplier_speaker=line.speaker,
            quote=quote,
            deal_type=deal_type,
            supplier_firm=bool(proposal.get("supplier_firm")),
            buyer_accepted=accepted,
            buyer_quote=buyer_quote,
            confidence=ceiling,
            **{field: value},
        )
    except ValueError as error:
        logger.warning("dropped a proposal the Deal rules refused: %s", error)
        return None


def propose_deals(
    transcript: Transcript,
    raw_text: str,
    client: httpx.Client | None = None,
) -> list[Deal]:
    """Ask a model what it sees, and keep only what survives checking.

    Raises AIError if the model could not be asked. Callers that must not
    fail should use `propose_quietly`.
    """
    if not transcript.ok or transcript.po_number is None:
        return []

    proposals = _ask(_transcript_for_prompt(transcript), client)
    ceiling = min(settings.ai_confidence_ceiling, AI_CONFIDENCE_CEILING)

    deals = []
    for proposal in proposals:
        deal = _as_deal(proposal, transcript, raw_text, ceiling)
        if deal is not None:
            deals.append(deal)

    logger.info(
        "model proposed %d, kept %d, for %s",
        len(proposals),
        len(deals),
        transcript.source_file,
    )
    return deals


def propose_quietly(
    transcript: Transcript,
    raw_text: str,
    client: httpx.Client | None = None,
) -> list[Deal]:
    """Same, but a model that cannot be reached costs nothing.

    An upload must not fail because a third party is down. The regex
    extractor has already run and its deals stand on their own.
    """
    if not is_enabled():
        return []
    try:
        return propose_deals(transcript, raw_text, client)
    except AIError as error:
        logger.error("the model was not usable for %s: %s", transcript.source_file, error)
        return []
