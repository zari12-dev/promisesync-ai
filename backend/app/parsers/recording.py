"""Turns a recorded meeting into the WEBVTT the transcript parser reads.

Zoom, Meet and Teams only hand back a written transcript on a paid plan. A
meeting recorded on the manager's own computer costs nothing, and the words
spoken in it are the same words. This module does the part that does not
need a speech model: naming who spoke, ordering what was said, and writing
it in the shape `parse_transcript` already understands.

Knowing who spoke matters more than it looks. A deal only counts when the
supplier was firm *and* the buyer accepted, so a transcript that cannot tell
the two apart produces no deal at all. Speech models do not say who is
talking, so this takes the answer from somewhere that already knows: Zoom's
"record a separate audio file for each participant" setting, which writes one
file per person with their name in it. One file per speaker, no guessing.
"""

from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass
from datetime import datetime

# Zoom writes "audioTom Hale.m4a"; Teams and Meet recordings are named by the
# person too. Anything we cannot read a name out of keeps the bare file name.
SPEAKER_FROM_FILE = re.compile(
    r"^(?:audio[_ -]?)?(?P<name>.+?)(?:[_ -]?\d+)?$", re.IGNORECASE
)

PLATFORMS = {"zoom", "teams", "meet"}


@dataclass(frozen=True)
class Spoken:
    """One stretch of speech, and who said it."""

    start: float          # seconds from the start of the meeting
    end: float
    speaker: str
    text: str


def speaker_from_filename(stem: str) -> str:
    """The person's name as the recording file gives it."""
    match = SPEAKER_FROM_FILE.match(stem.strip())
    name = (match.group("name") if match else stem).strip(" _-")
    return name or "Unknown speaker"


def timestamp(seconds: float) -> str:
    """Seconds as WEBVTT writes them: 00:01:02.500."""
    if seconds < 0:
        seconds = 0.0
    whole = int(seconds)
    millis = int(round((seconds - whole) * 1000))
    if millis == 1000:            # rounding carried into the next second
        whole, millis = whole + 1, 0
    hours, rest = divmod(whole, 3600)
    minutes, secs = divmod(rest, 60)
    return f"{hours:02d}:{minutes:02d}:{secs:02d}.{millis:03d}"


def build_vtt(
    spoken: list[Spoken],
    *,
    platform: str,
    meeting_at: datetime,
    buyer: str,
    supplier: str,
) -> str:
    """The recording as a WEBVTT file `parse_transcript` can read.

    The NOTE line is what the uploaded-file parser needs and what a platform
    export never carries: which platform, when, and which side is which.
    """
    platform = platform.strip().lower()
    if platform not in PLATFORMS:
        raise ValueError(
            f"Unknown platform {platform!r}. Use one of: {', '.join(sorted(PLATFORMS))}."
        )
    if not buyer.strip() or not supplier.strip():
        raise ValueError("Both a buyer and a supplier are needed to tell the sides apart.")

    lines = [
        "WEBVTT",
        f"NOTE {platform} call, {meeting_at:%Y-%m-%d %H:%M}. "
        f"Buyer: {buyer.strip()}. Supplier: {supplier.strip()}.",
    ]

    # Said in the order it was said, however the files were read.
    for said in sorted(spoken, key=lambda s: (s.start, s.speaker)):
        text = " ".join(said.text.split())
        if not text:
            continue
        lines.append("")
        lines.append(f"{timestamp(said.start)} --> {timestamp(said.end)}")
        # "Name: words" is how the parser tells the speaker from the speech,
        # so a colon inside a name would split it in the wrong place.
        lines.append(f"{said.speaker.replace(':', ' -')}: {text}")

    return "\n".join(lines) + "\n"


def suggested_filename(po_number: str | None, meeting_at: datetime) -> str:
    """A file name that still names the order if the meeting was not named.

    The parser falls back to the file name when nothing in the meeting says
    which order it was about, so putting it here costs nothing and sometimes
    saves the whole transcript.
    """
    when = f"{meeting_at:%Y-%m-%d}"
    if po_number and po_number.strip():
        return f"meeting-{when}-{po_number.strip()}.vtt"
    return f"meeting-{when}.vtt"


def read_audio(path):
    """One recording as the samples a speech model wants: 16 kHz, mono.

    Decoded with ffmpeg rather than a Python media library: ffmpeg opens
    every format a meeting is recorded in, and it does not pin the project
    to a library version that no longer builds on current Python.
    """
    import numpy as np

    command = [
        "ffmpeg", "-nostdin", "-loglevel", "error",
        "-i", str(path),
        "-f", "s16le", "-ac", "1", "-ar", "16000", "-",
    ]
    try:
        done = subprocess.run(command, capture_output=True, check=True)
    except FileNotFoundError:
        raise RuntimeError(
            "ffmpeg is not installed, and it is needed to read the recording. "
            "Install it with:  winget install Gyan.FFmpeg"
        ) from None
    except subprocess.CalledProcessError as error:
        detail = error.stderr.decode("utf-8", "replace").strip().splitlines()
        raise RuntimeError(
            f"ffmpeg could not read {path}: " + " ".join(detail[-2:])
        ) from error

    return np.frombuffer(done.stdout, dtype=np.int16).astype("float32") / 32768.0


def attribute(
    spoken: list[Spoken], *, buyer: str, vendor: str = ""
) -> tuple[list[Spoken], str]:
    """Label each speaker so the parser can tell the two sides apart.

    A recording gives names, not sides: "Tom Hale" and "Ana Reyes". The
    transcript's header names the supplier as the company — "Acme Wholesale
    Supply" — and nothing links the person to the company, so every supplier
    line reads as "unknown" and no deal is ever found. The transcript looks
    perfectly fine while finding nothing, which is the worst way to fail.

    So whoever is not us is labelled with the company they are here for, the
    way the platforms' own exports do it: "Tom Hale (Acme Wholesale Supply)".
    Returns the lines and the supplier name to put in the header, which must
    agree with them.
    """
    ours = buyer.strip().lower()
    first_of_ours = ours.split()[0] if ours else ""

    def is_us(speaker: str) -> bool:
        who = speaker.strip().lower()
        return bool(ours) and (ours in who or (first_of_ours and first_of_ours in who))

    others = [s.speaker for s in spoken if not is_us(s.speaker)]
    if not vendor.strip():
        # No company name to go on; the other person's own name is the side.
        return spoken, (others[0] if others else "Supplier")

    labelled = [
        said
        if is_us(said.speaker) or vendor.lower() in said.speaker.lower()
        else Spoken(
            start=said.start,
            end=said.end,
            speaker=f"{said.speaker} ({vendor})",
            text=said.text,
        )
        for said in spoken
    ]
    return labelled, vendor
