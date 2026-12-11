"""Reading a recordings folder the way a watcher has to read it.

A meeting recorded on somebody's computer arrives as a folder that appears
part-written and fills up over the next few minutes while the platform
converts it. A watcher that acts the moment it sees one transcribes half a
meeting and reports a deal that was never finished being discussed. So the
rules for "this recording is ready" and "which order is this" live here,
away from the loop that polls, where they can be tested without waiting.

Nothing here touches the network or the clock directly: the caller takes the
snapshots and passes them in.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

from app.parsers.transcript import PO_NUMBER, normalise_po

AUDIO = {".m4a", ".mp3", ".wav", ".mp4", ".m4v", ".aac", ".flac", ".ogg", ".opus", ".webm"}

# Zoom's own name for the folder holding one file per participant.
PER_PARTICIPANT = "Audio Record"

# A folder is named "2026-12-10 14.30.15 PO-104 — Acme Wholesale Supply".
# The date and time are the platform's; what follows is the meeting's name.
FOLDER_PREFIX = re.compile(r"^\d{4}-\d{2}-\d{2}[ _]\d{2}[.\-]\d{2}[.\-]\d{2}[ _]*")


def meeting_name(folder_name: str) -> str:
    """The meeting's name, with the platform's date and time stripped off."""
    return FOLDER_PREFIX.sub("", folder_name).strip()


def po_from_folder(folder_name: str) -> str | None:
    """Which order this recording is about, or None if it does not say.

    The order number is in the folder name because the meeting was booked
    with the order number in its title. A folder that does not name one is
    not guessed at: a recording attached to the wrong order is worse than a
    recording attached to none.
    """
    found = PO_NUMBER.search(folder_name)
    return normalise_po(found) if found else None


def vendor_from_folder(folder_name: str) -> str:
    """The supplier's name, if the meeting's title carried one.

    Booked meetings are named "PO-104 — Acme Wholesale Supply". Anything
    before the order number is the platform's timestamp, so the supplier is
    what follows it.
    """
    name = meeting_name(folder_name)
    found = PO_NUMBER.search(name)
    if not found:
        return ""
    return name[found.end():].strip(" -—–:·|_").strip()


def audio_in(folder: Path) -> list[Path]:
    """Every audio file to transcribe, preferring one file per speaker.

    A deal counts only when the supplier was firm and the buyer accepted, so
    a single mixed recording cannot produce one — there is no way to tell who
    spoke. Zoom writes one file per person into "Audio Record" when asked to,
    and that folder is taken in preference to the single combined file beside
    it.
    """
    per_person = folder / PER_PARTICIPANT
    if per_person.is_dir():
        found = sorted(p for p in per_person.iterdir() if p.suffix.lower() in AUDIO)
        if found:
            return found
    return sorted(p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in AUDIO)


def sizes_of(folder: Path) -> dict[str, int]:
    """What is in this folder right now: each audio file and how big it is."""
    return {str(p.relative_to(folder)): p.stat().st_size for p in audio_in(folder)}


def youngest_age(folder: Path, now: float) -> float | None:
    """Seconds since the most recently written file here changed.

    None when there is nothing to go on.
    """
    written = [p.stat().st_mtime for p in audio_in(folder)]
    return (now - max(written)) if written else None


def is_settled(
    before: dict[str, int],
    now: dict[str, int],
    *,
    age: float | None = None,
    quiet_seconds: float = 90.0,
) -> bool:
    """Whether the platform has finished writing this recording.

    Two ways to know, and both are needed.

    Two readings a while apart that agree: this is what catches a meeting
    that finishes while the watcher is running, which is the ordinary case.

    Or nothing has been written here for a good while: this is what catches a
    recording that was already finished before the watcher ever looked —
    every past meeting on the first run, and every meeting held while the
    computer was off. Without it the first sighting of a folder can only ever
    record its size and move on, so a single pass could never do anything at
    all, and a watcher started after a call would wait for a second poll it
    had no reason to wait for.

    An empty folder is never settled either way: a meeting that has only just
    started looks exactly like one whose files have stopped growing.
    """
    if not now:
        return False
    if before == now:
        return True
    return age is not None and age >= quiet_seconds


@dataclass
class Seen:
    """Which recordings have already been dealt with.

    Kept on disk so that restarting the watcher does not transcribe and
    upload every past meeting again. A folder is written down only after its
    transcript has been accepted, so a crash midway means it is retried
    rather than lost.
    """

    path: Path
    done: set[str]

    @classmethod
    def load(cls, path: Path) -> "Seen":
        try:
            stored = json.loads(path.read_text(encoding="utf-8"))
            done = set(stored.get("done", []))
        except (OSError, ValueError):
            done = set()        # unreadable is the same as empty, never a crash
        return cls(path=path, done=done)

    def __contains__(self, folder: Path) -> bool:
        return self.key(folder) in self.done

    def add(self, folder: Path) -> None:
        self.done.add(self.key(folder))
        self.save()

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(
            json.dumps({"done": sorted(self.done)}, indent=2), encoding="utf-8"
        )

    @staticmethod
    def key(folder: Path) -> str:
        """How one recording is told from another.

        The full path, because two meetings about the same order on the same
        day are two meetings, and the platform gives each its own folder.
        """
        return str(folder.resolve()).lower()


def candidates(root: Path) -> list[Path]:
    """Recording folders under the platform's recordings directory."""
    if not root.is_dir():
        return []
    return sorted(p for p in root.iterdir() if p.is_dir() and audio_in(p))
