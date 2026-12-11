"""Turning a recorded meeting into a transcript the rest of the app reads.

The point of these is that a meeting recorded on somebody's own computer
arrives at exactly the same place as one a paid platform exported: same
parser, same extractor, same rules. If that were not true, the free route
would be a second-class path that quietly behaves differently.
"""

from datetime import datetime

import pytest

from app.extraction import find_deals
from app.parsers.recording import (
    Spoken,
    attribute,
    build_vtt,
    speaker_from_filename,
    suggested_filename,
    timestamp,
)
from app.parsers.transcript import parse_transcript
from app.schemas.common import SourceType

WHEN = datetime(2026, 12, 10, 14, 30)


def vtt_of(spoken, **kwargs):
    options = dict(
        platform="zoom", meeting_at=WHEN, buyer="Purchasing", supplier="Tom Hale"
    )
    options.update(kwargs)
    return build_vtt(spoken, **options)


# ---------- the whole way through ----------

def test_a_recorded_meeting_becomes_a_transcript_the_parser_reads():
    """The free route and the paid route must end in the same place."""
    vtt = vtt_of(
        [
            Spoken(1.0, 6.0, "Tom Hale", "This is about PO 104."),
            Spoken(6.5, 12.0, "Tom Hale", "We'll give you ten percent off this order."),
            Spoken(12.5, 15.0, "Maria Purchasing", "Agreed, ten percent works."),
        ],
        supplier="Tom Hale",
        buyer="Maria Purchasing",
    )

    transcript = parse_transcript(vtt.encode("utf-8"), "meeting.vtt")

    assert transcript.ok, transcript.errors
    assert transcript.source is SourceType.ZOOM
    assert transcript.meeting_at == WHEN
    assert transcript.po_number == "PO-104"
    assert [line.side for line in transcript.lines] == ["supplier", "supplier", "buyer"]


def test_the_promise_in_a_recorded_meeting_is_found_like_any_other():
    """A discount said out loud on a free call is still a discount."""
    vtt = vtt_of(
        [
            Spoken(1.0, 5.0, "Tom Hale", "On PO 104 we'll apply a 10% discount."),
            Spoken(5.5, 8.0, "Maria Purchasing", "Agreed, that works for us."),
        ],
        supplier="Tom Hale",
        buyer="Maria Purchasing",
    )
    transcript = parse_transcript(vtt.encode("utf-8"), "meeting.vtt")

    deals = find_deals(transcript, vtt)

    assert deals, "a promise made on a recorded call was not found"
    assert any(d.percent == 10 for d in deals)


# ---------- who spoke ----------

def test_each_participant_file_names_its_speaker():
    """Zoom's per-participant recording is what makes the sides knowable."""
    assert speaker_from_filename("audioTom Hale") == "Tom Hale"
    assert speaker_from_filename("audio_Maria Reyes") == "Maria Reyes"
    assert speaker_from_filename("Tom Hale") == "Tom Hale"


def test_a_file_with_no_name_in_it_is_not_given_one():
    """Inventing a speaker would put words in somebody's mouth."""
    assert speaker_from_filename("   ") == "Unknown speaker"


def test_a_colon_in_a_name_cannot_split_the_line():
    """"Name: words" is how the parser separates speaker from speech."""
    vtt = vtt_of([Spoken(1.0, 2.0, "Tom: Sales", "Ten percent off.")])

    transcript = parse_transcript(vtt.encode("utf-8"), "m.vtt")

    assert transcript.ok, transcript.errors
    assert transcript.lines[0].text == "Ten percent off."


# ---------- order, time and shape ----------

def test_what_was_said_is_written_in_the_order_it_was_said():
    """Each speaker is transcribed from their own file, so the pieces arrive
    out of order; a meeting read out of order reads as nonsense."""
    vtt = vtt_of(
        [
            Spoken(9.0, 11.0, "Maria", "Agreed."),
            Spoken(1.0, 4.0, "Tom", "On PO 104."),
            Spoken(4.5, 8.0, "Tom", "Ten percent off."),
        ],
        buyer="Maria",
        supplier="Tom",
    )

    said = [line.text for line in parse_transcript(vtt.encode("utf-8"), "m.vtt").lines]

    assert said == ["On PO 104.", "Ten percent off.", "Agreed."]


@pytest.mark.parametrize(
    "seconds, written",
    [
        (0.0, "00:00:00.000"),
        (1.5, "00:00:01.500"),
        (61.25, "00:01:01.250"),
        (3661.125, "01:01:01.125"),
        (0.9999, "00:00:01.000"),   # rounding must not produce .1000
        (-1.0, "00:00:00.000"),
    ],
)
def test_a_time_is_written_the_way_webvtt_writes_it(seconds, written):
    assert timestamp(seconds) == written


def test_silence_is_not_written_as_a_line():
    """A speech model emits empty stretches; they are not speech."""
    vtt = vtt_of([Spoken(1.0, 2.0, "Tom", "   "), Spoken(3.0, 4.0, "Tom", "Ten percent.")])

    lines = parse_transcript(vtt.encode("utf-8"), "m.vtt").lines

    assert [line.text for line in lines] == ["Ten percent."]


# ---------- refusing to produce a transcript that lies ----------

def test_a_platform_we_do_not_know_is_refused():
    with pytest.raises(ValueError, match="Unknown platform"):
        vtt_of([Spoken(1.0, 2.0, "Tom", "Hello.")], platform="skype")


@pytest.mark.parametrize("missing", [{"buyer": ""}, {"supplier": "   "}])
def test_a_transcript_with_no_sides_is_refused(missing):
    """Without both sides every line reads as "unknown", and a deal needs a
    supplier who was firm and a buyer who accepted. Better to refuse than to
    write a transcript that can never produce one."""
    with pytest.raises(ValueError, match="buyer and a supplier"):
        vtt_of([Spoken(1.0, 2.0, "Tom", "Hello.")], **missing)


# ---------- the file name is a last resort ----------

def test_the_file_name_carries_the_order_when_it_is_known():
    assert suggested_filename("PO-104", WHEN) == "meeting-2026-12-10-PO-104.vtt"


def test_the_file_name_claims_no_order_when_none_is_known():
    """A made-up order in the file name would attach the meeting to it."""
    assert suggested_filename(None, WHEN) == "meeting-2026-12-10.vtt"
    assert suggested_filename("  ", WHEN) == "meeting-2026-12-10.vtt"


# ---------- tying a person to the side they are on ----------
#
# A recording gives names, not sides. The header names the supplier as a
# company, and nothing links "Tom Hale" to "Acme Wholesale Supply", so every
# supplier line read as "unknown" and no deal was ever found — while the
# transcript itself looked perfectly fine. That is the worst way to fail,
# and it is what these stop.

def test_the_other_side_is_tied_to_the_company_they_came_for():
    said = [
        Spoken(3, 6, "Tom Hale", "We'll give you a 10% discount."),
        Spoken(12, 14, "Zartaj Nadeem", "Okay, agreed."),
    ]

    lines, supplier = attribute(said, buyer="Zartaj Nadeem", vendor="Acme Wholesale Supply")
    transcript = parse_transcript(
        build_vtt(
            lines, platform="zoom", meeting_at=WHEN, buyer="Zartaj Nadeem", supplier=supplier
        ).encode("utf-8"),
        "m.vtt",
    )

    assert [line.side for line in transcript.lines] == ["supplier", "buyer"]


def test_a_recorded_meeting_finds_its_deal_end_to_end():
    """The whole point: names in, a usable promise out."""
    said = [
        Spoken(3, 6, "Tom Hale", "On PO 104 we'll give you a 10% discount."),
        Spoken(12, 14, "Zartaj Nadeem", "Okay, agreed."),
    ]
    lines, supplier = attribute(said, buyer="Zartaj Nadeem", vendor="Acme Wholesale Supply")
    vtt = build_vtt(
        lines, platform="zoom", meeting_at=WHEN, buyer="Zartaj Nadeem", supplier=supplier
    )
    transcript = parse_transcript(vtt.encode("utf-8"), "m.vtt")

    deals = find_deals(transcript, vtt)

    assert deals, "a promise made on a recorded call was not found"
    assert deals[0].supplier_firm and deals[0].buyer_accepted


def test_our_own_name_is_left_alone():
    """Labelling the buyer with the supplier's company would put our own
    words on the supplier's side, and an acceptance we never gave."""
    said = [Spoken(1, 2, "Zartaj Nadeem", "Agreed.")]

    lines, _ = attribute(said, buyer="Zartaj Nadeem", vendor="Acme")

    assert lines[0].speaker == "Zartaj Nadeem"


def test_a_first_name_is_enough_to_recognise_us():
    """Zoom shows whatever name somebody set, which is often the first only."""
    said = [Spoken(1, 2, "Zartaj", "Agreed.")]

    lines, _ = attribute(said, buyer="Zartaj Nadeem", vendor="Acme")

    assert lines[0].speaker == "Zartaj"


def test_a_name_already_carrying_the_company_is_not_labelled_twice():
    said = [Spoken(1, 2, "Tom (Acme Sales)", "10% off.")]

    lines, _ = attribute(said, buyer="Ana", vendor="Acme")

    assert lines[0].speaker == "Tom (Acme Sales)"


def test_with_no_company_known_the_person_is_the_side():
    """A meeting booked outside the tool has no vendor in its name. The
    other person's own name still separates the sides."""
    said = [
        Spoken(3, 6, "Tom Hale", "We'll give you a 10% discount."),
        Spoken(12, 14, "Ana Reyes", "Agreed."),
    ]

    lines, supplier = attribute(said, buyer="Ana Reyes", vendor="")

    assert supplier == "Tom Hale"
    assert lines == said
    transcript = parse_transcript(
        build_vtt(
            lines, platform="zoom", meeting_at=WHEN, buyer="Ana Reyes", supplier=supplier
        ).encode("utf-8"),
        "m.vtt",
    )
    assert [line.side for line in transcript.lines] == ["supplier", "buyer"]


def test_a_meeting_where_only_we_spoke_still_names_a_supplier():
    """build_vtt refuses an empty supplier, and a crash in an unattended
    watcher is worse than a transcript with nobody on the other side."""
    said = [Spoken(1, 2, "Ana Reyes", "Hello?")]

    _, supplier = attribute(said, buyer="Ana Reyes", vendor="")

    assert supplier == "Supplier"
