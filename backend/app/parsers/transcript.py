"""Reads a Teams or Zoom meeting transcript (WEBVTT) into speaker lines."""

import re
from dataclasses import dataclass, field
from datetime import datetime

from app.schemas.common import SourceType

NOTE = re.compile(
    r"^NOTE (?P<platform>\w+) call, (?P<when>\d{4}-\d{2}-\d{2} \d{2}:\d{2})\. "
    r"Buyer: (?P<buyer>.+?)\. Supplier: (?P<supplier>.+?)\.?$"
)
CUE_TIME = re.compile(r"^(\d{2}:\d{2}:\d{2}\.\d{3}) --> ")
SPEAKER = re.compile(r"^(?P<speaker>[^:]+):\s*(?P<text>.+)$")
# How a purchase order gets named out loud.
#
# Nobody says "pee-oh-hyphen-one-oh-four" in a meeting, and no transcription
# service writes a hyphen it did not hear. Zoom and Teams render the same
# spoken words as "PO 104", "P.O. 104" or "purchase order 104", and a
# pattern that only accepted "PO-104" matched none of them — so a real
# meeting produced no purchase order, and every promise made in it was
# dropped. The digits are what identify the order; the rest is spelling.
PO_NUMBER = re.compile(
    r"(?<![A-Za-z0-9])"
    r"(?:p\.?\s*o\.?|purchase\s+order)"      # PO, P.O., P O, purchase order
    r"(?:\s*(?:number|num|no\.?|is|was))?"     # "PO number 104", "the PO is 104"
    r"[\s:#\-]*"
    r"(\d{2,})",                                # the digits, which are the order
    re.IGNORECASE,
)


def normalise_po(match: re.Match) -> str:
    """One spelling for a purchase order, however it was said or written."""
    return f"PO-{match.group(1)}"


@dataclass
class TranscriptLine:
    start: str      # "00:00:08.500"
    speaker: str    # "Tom (Acme Sales)" or "Supplier"
    side: str       # "supplier", "buyer" or "unknown"
    text: str


@dataclass
class Transcript:
    source: SourceType | None = None
    meeting_at: datetime | None = None
    buyer: str = ""
    supplier: str = ""
    po_number: str | None = None
    source_file: str = ""
    lines: list[TranscriptLine] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors


def squashed(text: str) -> str:
    """Letters and digits only, lowercased.

    Zoom takes the spaces out of a display name when it writes the recording
    — "Zartaj Nadeem" is stored as "ZartajNadeem" — so matching the name as
    the person typed it never succeeds and their lines come back as
    "unknown". That is not a cosmetic problem: a deal counts only when the
    buyer accepted, and a buyer whose own words are unattributed can never
    accept one. Every promise made to them would be dropped in silence.
    """
    return re.sub(r"[^a-z0-9]", "", text.lower())


def side_of(speaker: str, buyer: str, supplier: str) -> str:
    """Zoom says 'Buyer'/'Supplier'. Teams says 'Tom (Acme Sales)'."""
    s = squashed(speaker)
    if s == "buyer" or (buyer and squashed(buyer) in s):
        return "buyer"
    if s == "supplier" or (supplier.split() and squashed(supplier.split()[0]) in s):
        return "supplier"
    return "unknown"


def parse_transcript(content: bytes, source_file: str) -> Transcript:
    result = Transcript(source_file=source_file)

    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        result.errors.append("Transcript is not UTF-8 text")
        return result

    rows = [r.strip() for r in text.splitlines()]
    if not rows or rows[0] != "WEBVTT":
        result.errors.append("Not a WEBVTT transcript (first line must be WEBVTT)")
        return result

    note = next((NOTE.match(r) for r in rows if r.startswith("NOTE")), None)
    if not note:
        result.errors.append("Missing NOTE line with platform, date, buyer and supplier")
        return result

    platform = note["platform"].lower()
    if platform not in {s.value for s in SourceType}:
        result.errors.append(f"Unknown meeting platform: {note['platform']}")
        return result

    result.source = SourceType(platform)
    result.meeting_at = datetime.strptime(note["when"], "%Y-%m-%d %H:%M")
    result.buyer = note["buyer"].strip()
    result.supplier = note["supplier"].strip()

    start = None
    for row in rows:
        time = CUE_TIME.match(row)
        if time:
            start = time.group(1)
            continue
        said = SPEAKER.match(row) if start else None
        if said and not row.startswith("NOTE"):
            speaker = said["speaker"].strip()
            result.lines.append(
                TranscriptLine(
                    start=start,
                    speaker=speaker,
                    side=side_of(speaker, result.buyer, result.supplier),
                    text=said["text"].strip(),
                )
            )
            start = None

    if not result.lines:
        result.errors.append("No spoken lines found in the transcript")
        return result

    # PO number: said in the meeting, otherwise taken from the file name
    in_text = PO_NUMBER.search(text) or PO_NUMBER.search(source_file)
    result.po_number = normalise_po(in_text) if in_text else None
    return result