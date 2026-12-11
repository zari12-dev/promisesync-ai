"""Telling speakers apart in a recording that mixed them together.

Zoom can write one file per person, and when it does there is nothing to work
out: the file names say who is who. But a meeting recorded on a phone, or one
where that setting was never switched on, arrives as a single file with
everybody in it — and a promise needs to know who offered and who accepted.
Without that the recording is useless, however clear the words are.

So the voices are separated here, and then one question has to be answered:
which of them is us. Getting it backwards is the worst outcome this file can
produce — the buyer would be read as offering the discount and the supplier
as accepting it, which is a deal that never happened, pointing the wrong way,
with a quote from the meeting to back it up. That is far worse than finding
nothing at all.

Everything here therefore refuses to answer rather than guess. The rule is
the same one the rest of the system follows: be certain, or say you are not.

The model work is kept at the bottom, behind `Ears`, so that every decision
above it can be tested without loading anything.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

# How alike two voices must be before they are called the same person.
# Cosine similarity on these embeddings runs near 0.0 for different speakers
# and well above 0.5 for the same one. The bar is set high because the cost
# of a wrong match is an inverted deal, while the cost of a missed one is a
# transcript somebody has to look at.
SAME_VOICE = 0.55

# And by how much the best match must beat the runner-up. Two speakers that
# both look like us mean the recording cannot be trusted to name us at all —
# a near-tie is the one case where a threshold on its own would quietly pick
# the wrong person.
CLEAR_WIN = 0.12

UNKNOWN = "Speaker"

# What goes in a transcript's header when the sides could not be told apart.
#
# The header is how the parser decides who is the buyer and who is the
# supplier, and it will not accept an empty one. Naming a real side here on
# a guess is the inversion this whole file exists to prevent, so a name that
# matches nobody goes in instead: both speakers then read as "unknown", no
# deal is extracted, and the words are still kept for a person to read.
# test_a_recording_that_cannot_name_the_sides_yields_no_deal holds this.
NOBODY = "Not identified"


@dataclass(frozen=True)
class Span:
    """A stretch of the recording where one person was speaking."""

    start: float
    end: float
    speaker: int

    @property
    def seconds(self) -> float:
        return max(0.0, self.end - self.start)


def cosine(left, right) -> float:
    """How alike two voiceprints are, from -1 to 1.

    Written out rather than pulled from a library: this is the one number the
    whole decision rests on, and it should be visible next to the rule that
    uses it.
    """
    import numpy as np

    a = np.asarray(left, dtype="float64")
    b = np.asarray(right, dtype="float64")
    size = float(np.linalg.norm(a) * np.linalg.norm(b))
    if size == 0.0:        # a silent slice has no voice in it to compare
        return 0.0
    return float(np.dot(a, b) / size)


def pick_ours(
    scores: dict[int, float],
    *,
    same_voice: float = SAME_VOICE,
    clear_win: float = CLEAR_WIN,
) -> int | None:
    """Which speaker is us, or None when the recording does not say clearly.

    None is a real answer here, not a failure. It means the transcript is
    still worth having but nobody may be placed on a side from it, so the
    deal waits for a person instead of being invented.
    """
    if not scores:
        return None

    ranked = sorted(scores.items(), key=lambda pair: pair[1], reverse=True)
    best, best_score = ranked[0]

    if best_score < same_voice:
        return None                     # nobody here sounds like us

    if len(ranked) > 1 and best_score - ranked[1][1] < clear_win:
        return None                     # two people might be us: pick neither

    return best


def name_speakers(
    spans: list[Span], *, ours: int | None, us: str, them: str
) -> dict[int, str]:
    """A name for each separated voice, honest about what is not known.

    With nobody recognised, everyone gets a plain numbered name. That reads
    as unfinished in the transcript, which is exactly right: the parser will
    place neither side, and a person decides.
    """
    found = sorted({span.speaker for span in spans})
    if ours is None:
        return {who: f"{UNKNOWN} {index + 1}" for index, who in enumerate(found)}

    others = [who for who in found if who != ours]
    names: dict[int, str] = {ours: us}
    for index, who in enumerate(others):
        # The far side is labelled with the company, which is what ties a
        # person to a side when the transcript is read back.
        names[who] = them if len(others) == 1 else f"{them} speaker {index + 1}"
    return names


def speaker_of(start: float, end: float, spans: list[Span]) -> int | None:
    """Whose words these are: the voice that was speaking for most of them.

    Transcription and separation cut the recording in different places, so
    the two never line up exactly. Most overlap is the only sound rule — the
    nearest span can belong to whoever happened to speak just before.
    """
    best: int | None = None
    longest = 0.0
    for span in spans:
        overlap = min(end, span.end) - max(start, span.start)
        if overlap > longest:
            longest, best = overlap, span.speaker
    return best


def attach(
    said: list[tuple[float, float, str]], spans: list[Span], names: dict[int, str]
) -> list[tuple[float, float, str, str]]:
    """Put a name to every transcribed line, dropping the ones nobody owns.

    A line that overlaps no separated speech is usually noise the transcriber
    turned into words. Keeping it would mean attributing something to a
    person who did not say it, so it goes.
    """
    placed = []
    for start, end, text in said:
        who = speaker_of(start, end, spans)
        if who is None or not text.strip():
            continue
        placed.append((start, end, names.get(who, f"{UNKNOWN} {who + 1}"), text.strip()))
    return placed


def longest_run(spans: list[Span], speaker: int) -> tuple[float, float] | None:
    """The clearest stretch of one person talking, to take a voiceprint from.

    A print taken from a two-second "mm-hm" matches nothing later. The
    longest run is the best sample the recording has to offer.
    """
    runs = [s for s in spans if s.speaker == speaker]
    if not runs:
        return None
    best = max(runs, key=lambda s: s.seconds)
    return (best.start, best.end)


class Voices:
    """The voiceprints this computer has learned, kept between meetings.

    Learned rather than asked for: when a per-participant recording comes in,
    the file named after us is already a clean sample of our own voice. So
    the computer picks it up from the recordings it is handling anyway, and
    mixed recordings start working on their own afterwards. Nobody is ever
    asked to read a sentence into a microphone.

    Only our own side is kept. Storing suppliers' voiceprints would mean
    holding biometric data about people who never agreed to it, to solve a
    problem that only needs one voice answered: which one is ours.
    """

    def __init__(self, path: Path, prints: list[list[float]] | None = None):
        self.path = path
        self.prints = prints or []

    @classmethod
    def load(cls, path: Path) -> "Voices":
        try:
            stored = json.loads(path.read_text(encoding="utf-8"))
            prints = [list(map(float, p)) for p in stored.get("ours", [])]
        except (OSError, ValueError, TypeError):
            prints = []        # unreadable is the same as not yet learned
        return cls(path, prints)

    @property
    def known(self) -> bool:
        return bool(self.prints)

    def learn(self, print_: list[float], *, keep: int = 5) -> None:
        """Remember another sample of our voice.

        Several are kept because one recording may catch somebody with a cold,
        on a bad microphone, or in a noisy room, and a single print taken on
        such a day would stop matching them for good.
        """
        self.prints.append([float(x) for x in print_])
        self.prints = self.prints[-keep:]
        self.save()

    def score(self, print_) -> float:
        """How much this voice sounds like ours, at its most favourable.

        The best of the stored samples, not the average: averaging a clear
        recording with a poor one buries the clear one.
        """
        return max((cosine(print_, mine) for mine in self.prints), default=0.0)

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps({"ours": self.prints}), encoding="utf-8")


# ---------------------------------------------------------------- the models


class Ears:
    """The models that separate voices and measure them.

    Kept behind one class so that everything above can be tested without
    loading anything, and so the rest of the program never has to know which
    speech library is in use. These run on this computer: no audio leaves it,
    which is the point of the whole arrangement.
    """

    def __init__(self, segmentation: Path, embedding: Path, speakers: int = 2):
        import sherpa_onnx as sherpa

        self._sherpa = sherpa
        self._config = sherpa.OfflineSpeakerDiarizationConfig(
            segmentation=sherpa.OfflineSpeakerSegmentationModelConfig(
                pyannote=sherpa.OfflineSpeakerSegmentationPyannoteModelConfig(
                    model=str(segmentation)
                )
            ),
            embedding=sherpa.SpeakerEmbeddingExtractorConfig(model=str(embedding)),
            # Told to expect two sides, because that is what a buyer-supplier
            # call is. Left to decide for itself it splits one person across
            # two labels whenever their tone changes.
            clustering=sherpa.FastClusteringConfig(num_clusters=speakers),
            min_duration_on=0.3,
            min_duration_off=0.5,
        )
        if not self._config.validate():
            raise RuntimeError(
                "The speaker models would not load. Check that both files are "
                f"there:\n  {segmentation}\n  {embedding}"
            )
        self._split = sherpa.OfflineSpeakerDiarization(self._config)
        self._print = sherpa.SpeakerEmbeddingExtractor(
            sherpa.SpeakerEmbeddingExtractorConfig(model=str(embedding))
        )
        self.sample_rate = self._split.sample_rate

    def separate(self, audio) -> list[Span]:
        """Who was speaking when."""
        return [
            Span(start=s.start, end=s.end, speaker=s.speaker)
            for s in self._split.process(audio).sort_by_start_time()
        ]

    def voiceprint(self, audio) -> list[float]:
        """A measurement of one voice, for comparing against another."""
        stream = self._print.create_stream()
        stream.accept_waveform(sample_rate=self.sample_rate, waveform=audio)
        stream.input_finished()
        return list(self._print.compute(stream))
