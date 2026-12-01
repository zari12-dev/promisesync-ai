from datetime import datetime
from pathlib import Path

from app.parsers.transcript import parse_transcript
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