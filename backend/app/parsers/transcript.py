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
PO_NUMBER = re.compile(r"(?<![A-Za-z0-9])PO-\d+")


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


def side_of(speaker: str, buyer: str, supplier: str) -> str:
    """Zoom says 'Buyer'/'Supplier'. Teams says 'Tom (Acme Sales)'."""
    s = speaker.lower()
    if s == "buyer" or buyer.lower() in s:
        return "buyer"
    if s == "supplier" or supplier.split()[0].lower() in s:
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
    result.po_number = in_text.group(0) if in_text else None
    return result