"""Finding the promises in a transcript.

Two finders, one answer. `deals.extract_deals` is the rule-based one that has
always run; `ai.propose_quietly` asks a language model as well, when one is
configured. `find_deals` runs both and merges them.

The rules win every tie. A regex deal is deterministic, reproducible and
explainable in an audit — if both finders see the same promise, the one that
can be re-derived from the text years later is the one that is kept.
"""

import logging

import httpx

from app.extraction import ai
from app.extraction.deals import extract_deals
from app.parsers.transcript import Transcript
from app.schemas.deal import Deal

logger = logging.getLogger("promisesync.extraction")

__all__ = ["find_deals", "extract_deals", "ai"]


def _identity(deal: Deal) -> tuple[str, str]:
    """What makes two findings the same promise."""
    return (deal.quote, deal.deal_type.value)


def find_deals(
    transcript: Transcript,
    raw_text: str,
    client: httpx.Client | None = None,
) -> list[Deal]:
    """Every promise in this transcript, from both finders.

    The model is asked only when AI_BACKEND names one, and never in a way
    that can fail the upload: if it cannot be reached, the rule-based deals
    are returned alone, exactly as before this module existed.
    """
    found = extract_deals(transcript, raw_text)

    if not ai.is_enabled():
        return found

    seen = {_identity(deal) for deal in found}
    added = 0
    for deal in ai.propose_quietly(transcript, raw_text, client):
        if _identity(deal) in seen:
            continue        # the rules already have it, and theirs is better
        seen.add(_identity(deal))
        found.append(deal)
        added += 1

    if added:
        logger.info(
            "the model found %d promise(s) the rules missed in %s",
            added,
            transcript.source_file,
        )
    return found
