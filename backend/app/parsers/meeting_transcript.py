"""Turns a transcript fetched from a meeting platform into a Transcript.

The existing `app/parsers/transcript.py` reads the files in `tests/fixtures`,
which carry a hand-written header:

    NOTE Teams call, 2026-11-05 14:20. Buyer: Acme. Supplier: Tom.

**Real transcripts have no such line.** Zoom, Teams and Meet do not write one,
so that parser would reject every file they produce. The metadata it needs —
when the meeting was, who hosted it, what it was called — comes from the API
response instead, which is what this module joins together.

**Deciding who is the supplier.** A transcript names speakers, not sides. The
people in the reviewing organisation are known (they have accounts), so a
speaker whose display name matches one of them is the buyer, and everyone else
is the supplier. That is a heuristic, and it is the honest weak point of this
path: someone attending under a different display name will be read as the
supplier. It fails safe — a buyer line misread as supplier produces a deal with
no acceptance, which is shown but not counted, so the invoice goes to a person
rather than being settled on a guess.
"""

import re
from datetime import datetime

from app.connectors.base import FetchedTranscript
from app.parsers.transcript import (
    PO_NUMBER,
    Transcript,
    TranscriptLine,
    normalise_po,
)
from app.schemas.common import SourceType

# Zoom writes 00:00:08.500, Teams writes 0:00:08.500, some tools omit the hour
CUE_TIME = re.compile(r"^(?:\d{1,3}:)?\d{1,2}:\d{2}[.,]\d{1,3}\s*-->")
# Teams writes the speaker as a voice span; Zoom puts it before a colon
VOICE_SPAN = re.compile(r"^<v\s+([^>]+)>(.*?)(?:</v>)?$", re.IGNORECASE)
SPEAKER_COLON = re.compile(r"^(?P<speaker>[^:]{1,80}):\s*(?P<text>.+)$")

NOISE = {"WEBVTT", ""}


def read_cues(body: str) -> list[tuple[str, str]]:
    """(speaker, text) for every spoken cue in a WEBVTT body.

    Cue numbers, timings and blank lines are skipped. A cue with no speaker is
    attributed to whoever spoke last, since platforms split long turns.
    """
    said: list[tuple[str, str]] = []
    last_speaker = ""

    for raw in body.splitlines():
        line = raw.strip()
        if line in NOISE or line.startswith("NOTE") or CUE_TIME.match(line):
            continue
        if line.isdigit():  # a cue number
            continue

        voice = VOICE_SPAN.match(line)
        if voice:
            last_speaker = voice.group(1).strip()
            text = voice.group(2).strip()
            if text:
                said.append((last_speaker, text))
            continue

        spoken = SPEAKER_COLON.match(line)
        if spoken and not spoken.group("speaker").strip().replace(":", "").isdigit():
            last_speaker = spoken.group("speaker").strip()
            said.append((last_speaker, spoken.group("text").strip()))
            continue

        if line:
            said.append((last_speaker, line))

    return said


def side_for(speaker: str, our_people: set[str]) -> str:
    """Buyer if the speaker is one of ours, supplier otherwise."""
    name = (speaker or "").strip().lower()
    if not name:
        return "unknown"
    if name in our_people:
        return "buyer"
    # Platforms append things like "(Guest)" or an organisation name
    return "buyer" if any(person and person in name for person in our_people) else "supplier"


def build(
    fetched: FetchedTranscript,
    source: SourceType,
    our_people: set[str],
    our_domain: str = "",
) -> Transcript:
    """One fetched transcript as the shape the deal extractor already reads."""
    result = Transcript(source_file=fetched.source_file)
    result.source = source
    result.meeting_at = fetched.started_at.replace(tzinfo=None)

    people = {p.strip().lower() for p in our_people if p and p.strip()}

    if fetched.utterances is not None:
        said = list(fetched.utterances)
    elif fetched.vtt:
        said = read_cues(fetched.vtt)
    else:
        result.errors.append("The transcript was empty")
        return result

    if not said:
        result.errors.append("No spoken lines were found in the transcript")
        return result

    for index, (speaker, text) in enumerate(said):
        if not text:
            continue
        result.lines.append(
            TranscriptLine(
                start=f"{index:08d}",
                speaker=speaker or "Unknown speaker",
                side=side_for(speaker, people),
                text=text,
            )
        )

    buyers = [line.speaker for line in result.lines if line.side == "buyer"]
    suppliers = [line.speaker for line in result.lines if line.side == "supplier"]
    result.buyer = buyers[0] if buyers else (our_domain or "us")
    result.supplier = suppliers[0] if suppliers else ""

    # The PO is normally said in the meeting; the title is the fallback
    spoken_text = "\n".join(line.text for line in result.lines)
    found = PO_NUMBER.search(spoken_text) or PO_NUMBER.search(fetched.title or "")
    result.po_number = normalise_po(found) if found else None

    if result.po_number is None:
        result.errors.append(
            "No PO number was mentioned in the meeting or its title, so there is "
            "nothing to attach a deal to"
        )

    return result


def raw_text(fetched: FetchedTranscript) -> str:
    """What the extractor checks a quote against word for word."""
    if fetched.vtt:
        return fetched.vtt
    return "\n".join(text for _, text in (fetched.utterances or []))


def as_file_bytes(fetched: FetchedTranscript) -> bytes:
    """The transcript as a file, so it can be kept as evidence like an upload."""
    if fetched.vtt:
        return fetched.vtt.encode("utf-8")
    lines = "\n".join(
        f"{speaker}: {text}" for speaker, text in (fetched.utterances or [])
    )
    header = f"WEBVTT\n\nNOTE {fetched.title} — {fetched.started_at:%Y-%m-%d %H:%M}\n\n"
    return (header + lines).encode("utf-8")


def default_since(latest: datetime | None, days: int) -> datetime:
    """Where a sync starts: just after the last one, or a window back."""
    from datetime import timedelta, timezone

    if latest is not None:
        return latest if latest.tzinfo else latest.replace(tzinfo=timezone.utc)
    return datetime.now(timezone.utc) - timedelta(days=days)
