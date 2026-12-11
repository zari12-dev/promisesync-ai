import pytest

from datetime import datetime
from pathlib import Path

from app.parsers.transcript import parse_transcript, side_of
from app.schemas.common import SourceType

FIXTURES = Path(__file__).parent / "fixtures"
TEAMS = (FIXTURES / "transcript_teams_PO-104.vtt").read_bytes()
ZOOM = (FIXTURES / "transcript_zoom_PO-120.vtt").read_bytes()


def test_teams_transcript_header_is_read():
    t = parse_transcript(TEAMS, "transcript_teams_PO-104.vtt")

    assert t.ok
    assert t.source == SourceType.TEAMS
    assert t.meeting_at == datetime(2026, 11, 5, 14, 20)
    assert t.buyer == "Purchasing"
    assert t.supplier == "Acme Wholesale Supply (Sales)"
    assert t.po_number == "PO-104"


def test_teams_speakers_get_the_right_side():
    t = parse_transcript(TEAMS, "transcript_teams_PO-104.vtt")

    sides = [(line.speaker, line.side) for line in t.lines]
    assert sides == [
        ("Maria (Purchasing)", "buyer"),
        ("Tom (Acme Sales)", "supplier"),
        ("Tom (Acme Sales)", "supplier"),
        ("Maria (Purchasing)", "buyer"),
        ("Tom (Acme Sales)", "supplier"),
        ("Maria (Purchasing)", "buyer"),
    ]


def test_teams_line_text_is_kept_word_for_word():
    t = parse_transcript(TEAMS, "transcript_teams_PO-104.vtt")

    assert t.lines[2].start == "00:00:08.500"
    assert t.lines[2].text == (
        "We'll ship 90 now and I can apply a $50 late-delivery credit on the invoice."
    )


def test_zoom_transcript_is_read():
    t = parse_transcript(ZOOM, "transcript_zoom_PO-120.vtt")

    assert t.ok
    assert t.source == SourceType.ZOOM
    assert t.meeting_at == datetime(2026, 11, 18, 16, 0)
    assert [line.side for line in t.lines] == ["buyer", "supplier", "buyer", "supplier"]
    assert t.lines[1].text.startswith("Probably we can do a 3% discount")


def test_zoom_po_number_comes_from_the_file_name():
    # The Zoom call never says "PO-120", so the file name is used
    t = parse_transcript(ZOOM, "transcript_zoom_PO-120.vtt")

    assert t.po_number == "PO-120"


def test_windows_line_endings_are_fine():
    t = parse_transcript(TEAMS.replace(b"\n", b"\r\n"), "transcript_teams_PO-104.vtt")

    assert t.ok
    assert len(t.lines) == 6


def test_file_without_webvtt_header_is_an_error():
    t = parse_transcript(TEAMS.replace(b"WEBVTT", b"HELLO"), "x.vtt")

    assert not t.ok
    assert "WEBVTT" in t.errors[0]


def test_file_without_note_line_is_an_error():
    lines = [l for l in TEAMS.split(b"\n") if not l.startswith(b"NOTE")]
    t = parse_transcript(b"\n".join(lines), "x.vtt")

    assert not t.ok
    assert "NOTE" in t.errors[0]

# ---------- a purchase order as people actually say it ----------
#
# Nobody says "pee-oh-hyphen-one-oh-four", and no transcription service
# writes a hyphen it did not hear. The pattern used to accept only the
# written form "PO-104", so a real Zoom or Teams meeting carried no
# purchase order and every promise made in it was dropped.

def vtt(said: str) -> bytes:
    return (
        "WEBVTT\n\n"
        "NOTE zoom call, 2026-11-05 10:00. Buyer: Ana Reyes. Supplier: Tom Hale.\n\n"
        "00:00:01.000 --> 00:00:06.000\n"
        f"Tom Hale: {said}\n"
    ).encode("utf-8")


@pytest.mark.parametrize(
    "said",
    [
        "PO-104",                     # written down
        "PO 104",                     # what Zoom usually writes
        "P.O. 104",
        "P O 104",
        "po-104",
        "purchase order 104",
        "Purchase Order No. 104",
        "PO number 104",
        "PO#104",
        "the PO is 104",
    ],
)
def test_a_purchase_order_is_recognised_however_it_is_said(said):
    result = parse_transcript(vtt(said), "meeting.vtt")

    assert result.ok, result.errors
    assert result.po_number == "PO-104", f"{said!r} was not understood"


@pytest.mark.parametrize("said", ["expo 104", "repo 2024", "shipping 104", "we shipped 104 units"])
def test_a_number_that_is_not_an_order_is_left_alone(said):
    """Widening the pattern must not make it see orders that were never
    mentioned: a wrong PO would check an invoice against someone else's."""
    result = parse_transcript(vtt(said), "meeting.vtt")

    assert result.po_number is None, f"{said!r} was mistaken for an order"


def test_the_file_name_is_still_a_fallback():
    """A meeting where nobody says the number, but the file says it."""
    result = parse_transcript(vtt("We agreed a credit."), "transcript_zoom_PO-120.vtt")

    assert result.po_number == "PO-120"


def test_what_was_spoken_beats_the_file_name():
    """The file name is somebody's filing. What was said is the evidence."""
    result = parse_transcript(vtt("This is about PO 104."), "transcript_zoom_PO-120.vtt")

    assert result.po_number == "PO-104"


# ---------- a name the platform wrote its own way ----------

@pytest.mark.parametrize(
    "speaker, buyer, expected",
    [
        # Word for word how Zoom wrote it in a real recording on 11 Dec 2026
        ("ZartajNadeem", "Zartaj Nadeem", "buyer"),
        ("Zartaj.Nadeem", "Zartaj Nadeem", "buyer"),
        ("ZARTAJNADEEM", "Zartaj Nadeem", "buyer"),
        ("Zartaj Nadeem", "Zartaj Nadeem", "buyer"),
        # Teams writes it the other way round, and must keep working
        ("Maria (Purchasing)", "Purchasing", "buyer"),
        ("Buyer", "Purchasing", "buyer"),
    ],
)
def test_the_buyer_is_recognised_however_the_platform_spells_the_name(
    speaker, buyer, expected
):
    """Zoom stores a display name with the spaces taken out.

    "Zartaj Nadeem" is written "ZartajNadeem", so a plain containment test
    against the typed name fails and the buyer's own lines are filed as
    "unknown". That is silent and total: a deal counts only when the buyer
    accepted, so every promise made to that buyer is dropped without a word.
    """
    assert side_of(speaker, buyer, "Acme Wholesale Supply") == expected


def test_somebody_who_is_neither_is_still_neither():
    """The fix must not turn a stranger on the call into one of the two sides."""
    assert side_of("Priya Shah", "Zartaj Nadeem", "Acme Wholesale Supply") == "unknown"


def test_the_real_zoom_recording_attributes_both_sides():
    """The shape the watcher actually produced, end to end."""
    raw = (
        "WEBVTT\n"
        "NOTE zoom call, 2026-12-11 02:08. Buyer: Zartaj Nadeem. "
        "Supplier: Acme Wholesale Supply.\n\n"
        "00:00:14.700 --> 00:00:30.660\n"
        "ZartajNadeem: Agreed, that works for us.\n\n"
        "00:00:20.850 --> 00:00:27.850\n"
        "Alisupplier (Acme Wholesale Supply): We'll take $200 off the invoice.\n"
    )
    parsed = parse_transcript(raw.encode("utf-8"), "live-PO-104.vtt")

    sides = [line.side for line in parsed.lines]
    assert "unknown" not in sides
    assert sides == ["buyer", "supplier"]
