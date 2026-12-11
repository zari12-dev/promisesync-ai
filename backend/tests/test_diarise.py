"""Telling two voices apart in one recording, and refusing to guess which is which.

The danger this file guards is specific. If the sides are swapped, the tool
reads the buyer as offering the discount and the supplier as accepting it —
a deal that never happened, pointing the wrong way, quoted from a real
meeting. Nobody reviewing it would see anything odd. So every test here is
about the same thing: be certain, or say you are not.
"""

import json
from datetime import datetime

import pytest

from app.parsers.diarise import (
    CLEAR_WIN,
    SAME_VOICE,
    Span,
    Voices,
    attach,
    cosine,
    longest_run,
    name_speakers,
    pick_ours,
    speaker_of,
)

WHEN = datetime(2026, 12, 11, 9, 15)

# Two speakers, as a mixed recording of a short call comes out.
CALL = [
    Span(0.2, 2.0, 0),      # supplier, greeting
    Span(3.0, 6.0, 0),      # supplier, the offer
    Span(13.1, 17.9, 1),    # buyer, accepting
]


# ---------------- comparing two voices ----------------

def test_the_same_voiceprint_matches_itself():
    assert cosine([1.0, 2.0, 3.0], [1.0, 2.0, 3.0]) == pytest.approx(1.0)


def test_loudness_does_not_change_who_somebody_is():
    """The same person on a quieter microphone is still the same person."""
    assert cosine([1.0, 2.0, 3.0], [10.0, 20.0, 30.0]) == pytest.approx(1.0)


def test_unrelated_voices_do_not_match():
    assert cosine([1.0, 0.0], [0.0, 1.0]) == pytest.approx(0.0)


def test_silence_matches_nobody_rather_than_crashing():
    """A slice with nothing in it has no voice to compare, and an unattended
    watcher must not fall over on one."""
    assert cosine([0.0, 0.0], [1.0, 2.0]) == 0.0


# ---------------- deciding which speaker is us ----------------

def test_a_clear_match_is_recognised():
    assert pick_ours({0: 0.11, 1: 0.83}) == 1


def test_nobody_sounding_like_us_means_nobody_is_named():
    """A supplier-only recording, or a meeting somebody else hosted."""
    assert pick_ours({0: 0.20, 1: 0.31}) is None


def test_two_people_who_both_sound_like_us_name_neither():
    """The one case a threshold alone gets wrong: both are over the bar, so
    picking the higher would be a coin toss, and a coin toss here inverts the
    deal half the time."""
    assert pick_ours({0: 0.80, 1: 0.76}) is None


def test_a_match_only_just_over_the_bar_still_has_to_win_clearly():
    assert pick_ours({0: SAME_VOICE + 0.01, 1: SAME_VOICE}) is None


def test_one_speaker_who_is_us_is_enough():
    """Nobody to beat, so no margin is required."""
    assert pick_ours({0: 0.90}) == 0


def test_a_recording_with_nothing_in_it_names_nobody():
    assert pick_ours({}) is None


def test_the_margin_is_what_separates_a_tie_from_a_win():
    assert pick_ours({0: 0.90, 1: 0.90 - CLEAR_WIN - 0.01}) == 0
    assert pick_ours({0: 0.90, 1: 0.90 - CLEAR_WIN + 0.01}) is None


# ---------------- naming the separated voices ----------------

def test_once_we_are_recognised_the_other_side_is_the_supplier():
    names = name_speakers(CALL, ours=1, us="Zartaj Nadeem", them="Acme Wholesale Supply")

    assert names == {1: "Zartaj Nadeem", 0: "Acme Wholesale Supply"}


def test_with_nobody_recognised_no_side_is_claimed():
    """This is what keeps a deal from being invented. Plain numbered names
    read as unfinished, the parser places neither side, and a person
    decides — which is right, because the recording genuinely does not say."""
    names = name_speakers(CALL, ours=None, us="Zartaj Nadeem", them="Acme")

    assert names == {0: "Speaker 1", 1: "Speaker 2"}
    assert "Zartaj" not in str(names)
    assert "Acme" not in str(names)


def test_several_people_on_the_far_side_are_kept_apart():
    """Two from the supplier is a normal call, and merging them would put one
    person's words in another's mouth."""
    spans = CALL + [Span(19.0, 21.0, 2)]

    names = name_speakers(spans, ours=1, us="Ana", them="Acme")

    assert names[1] == "Ana"
    assert names[0] != names[2]
    assert "Acme" in names[0] and "Acme" in names[2]


# ---------------- putting words to voices ----------------

def test_words_go_to_whoever_was_speaking_through_most_of_them():
    """The transcriber and the separator cut the audio in different places,
    so they never line up exactly."""
    assert speaker_of(3.1, 5.8, CALL) == 0
    assert speaker_of(13.2, 17.0, CALL) == 1


def test_a_line_straddling_two_speakers_goes_to_the_larger_share():
    spans = [Span(0.0, 10.0, 0), Span(10.0, 20.0, 1)]

    assert speaker_of(8.0, 13.0, spans) == 1     # 2s of the first, 3s of the second
    assert speaker_of(8.0, 11.0, spans) == 0     # 2s of the first, 1s of the second


def test_words_nobody_was_speaking_through_belong_to_nobody():
    """Usually background noise the transcriber turned into words."""
    assert speaker_of(8.0, 9.0, CALL) is None


def test_a_line_owned_by_nobody_is_dropped_not_guessed_at():
    """Keeping it would put words in a person's mouth that they did not say."""
    said = [(3.1, 5.8, "We'll give you 10% off."), (8.0, 9.0, "...")]

    placed = attach(said, CALL, {0: "Tom (Acme)", 1: "Ana"})

    assert [line[2] for line in placed] == ["Tom (Acme)"]


def test_empty_transcription_is_dropped():
    said = [(3.1, 5.8, "   ")]

    assert attach(said, CALL, {0: "Tom (Acme)"}) == []


def test_each_line_keeps_its_timing_and_its_words():
    said = [(3.1, 5.8, "  We'll give you 10% off.  ")]

    assert attach(said, CALL, {0: "Tom (Acme)"}) == [
        (3.1, 5.8, "Tom (Acme)", "We'll give you 10% off.")
    ]


# ---------------- picking a sample to learn a voice from ----------------

def test_the_longest_stretch_is_taken_as_the_sample():
    """A voiceprint from a two-second 'mm-hm' matches nothing afterwards."""
    assert longest_run(CALL, 0) == (3.0, 6.0)


def test_a_speaker_who_never_spoke_offers_no_sample():
    assert longest_run(CALL, 9) is None


# ---------------- remembering our own voice ----------------

def test_a_learned_voice_survives_a_restart(tmp_path):
    path = tmp_path / "voices.json"
    Voices.load(path).learn([0.1, 0.9])

    assert Voices.load(path).known


def test_nothing_is_known_before_anything_is_learned(tmp_path):
    assert Voices.load(tmp_path / "voices.json").known is False


def test_a_voice_is_scored_against_its_best_sample_not_its_average(tmp_path):
    """One meeting may catch somebody on a bad microphone. Averaging a clear
    sample with a poor one buries the clear one and stops matching them."""
    voices = Voices(tmp_path / "v.json", prints=[[1.0, 0.0], [0.0, 1.0]])

    assert voices.score([1.0, 0.0]) == pytest.approx(1.0)


def test_several_samples_are_kept_but_not_forever(tmp_path):
    voices = Voices(tmp_path / "v.json")
    for n in range(9):
        voices.learn([float(n), 1.0])

    assert len(voices.prints) == 5
    assert voices.prints[-1] == [8.0, 1.0]


def test_an_unreadable_store_is_treated_as_empty_not_a_crash(tmp_path):
    """Unattended: a corrupt file must cost one unrecognised meeting, not a
    watcher that stops running."""
    broken = tmp_path / "v.json"
    broken.write_text("{ not json", encoding="utf-8")

    assert Voices.load(broken).known is False


def test_only_our_own_voice_is_ever_stored(tmp_path):
    """Keeping suppliers' voiceprints would mean holding biometric data about
    people who never agreed to it, to answer a question that only needs one
    voice: which one is ours."""
    path = tmp_path / "v.json"
    Voices.load(path).learn([0.1, 0.9])

    stored = json.loads(path.read_text(encoding="utf-8"))

    assert list(stored) == ["ours"]


# ---------------- the whole decision, end to end ----------------

def test_a_mixed_recording_we_are_recognised_in_names_both_sides():
    scores = {0: 0.09, 1: 0.88}

    names = name_speakers(
        CALL, ours=pick_ours(scores), us="Zartaj Nadeem", them="Acme Wholesale Supply"
    )
    placed = attach(
        [(3.1, 5.8, "We'll give you 10% off."), (13.2, 17.0, "Agreed.")], CALL, names
    )

    assert [line[2] for line in placed] == ["Acme Wholesale Supply", "Zartaj Nadeem"]


def test_a_mixed_recording_we_are_not_recognised_in_claims_nothing():
    """The transcript is still worth having. What it must not do is assert a
    side, because asserting the wrong one is how a deal gets inverted."""
    scores = {0: 0.30, 1: 0.33}

    names = name_speakers(
        CALL, ours=pick_ours(scores), us="Zartaj Nadeem", them="Acme Wholesale Supply"
    )
    placed = attach(
        [(3.1, 5.8, "We'll give you 10% off."), (13.2, 17.0, "Agreed.")], CALL, names
    )

    assert [line[2] for line in placed] == ["Speaker 1", "Speaker 2"]


# ---------- a transcript that will not say who spoke ----------

def test_a_recording_that_cannot_name_the_sides_yields_no_deal():
    """The contract behind NOBODY, which is otherwise only a string.

    The transcript's header is how the parser decides who is the buyer and
    who the supplier, and it will not accept an empty one. So when the voices
    could not be matched, a name that belongs to nobody goes in: both
    speakers read as "unknown", nothing is extracted, and the words survive
    for a person to read.

    If the parser ever starts placing a side here, a recording whose speakers
    are a coin toss would begin producing deals, and an inverted deal reads
    exactly like a real one.
    """
    from app.extraction import find_deals
    from app.parsers.diarise import NOBODY
    from app.parsers.recording import Spoken, build_vtt
    from app.parsers.transcript import parse_transcript

    vtt = build_vtt(
        [
            Spoken(3, 6, "Speaker 1", "On PO 104 we'll give you a 10% discount."),
            Spoken(13, 15, "Speaker 2", "Okay, agreed."),
        ],
        platform="zoom",
        meeting_at=WHEN,
        buyer=NOBODY,
        supplier=NOBODY,
    )
    transcript = parse_transcript(vtt.encode("utf-8"), "meeting-2026-12-11-PO-104.vtt")

    assert [line.side for line in transcript.lines] == ["unknown", "unknown"]
    assert find_deals(transcript, vtt) == []


def test_the_words_are_still_kept_when_the_sides_are_not_known():
    """Losing a real promise because nobody could be named would be its own
    kind of failure: somebody can read it and say who said what."""
    from app.parsers.diarise import NOBODY
    from app.parsers.recording import Spoken, build_vtt
    from app.parsers.transcript import parse_transcript

    vtt = build_vtt(
        [Spoken(3, 6, "Speaker 1", "On PO 104 we'll give you a 10% discount.")],
        platform="zoom", meeting_at=WHEN, buyer=NOBODY, supplier=NOBODY,
    )
    transcript = parse_transcript(vtt.encode("utf-8"), "m.vtt")

    assert "10% discount" in transcript.lines[0].text
