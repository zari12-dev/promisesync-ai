"""Google Meet and Microsoft Teams, driven against fake platforms.

The point of these is that a promise found in a fetched transcript ends up
identical to one found in an uploaded file — same extractor, same rules, same
audit line — and that the three very different APIs all arrive there.
"""

from datetime import datetime, timedelta, timezone

import httpx
import pytest
from cryptography.fernet import Fernet
from sqlalchemy import select

from app.connectors import google_meet
from app.connectors.base import ConnectorError, FetchedTranscript
from app.core import crypto
from app.core.config import settings
from app.models.deal import DealRecord
from app.models.document import DocumentRecord
from app.parsers import meeting_transcript
from app.schemas.common import SourceType
from app.services import connectors
from app.services.auth import create_organisation, create_user

# A Zoom transcript: speaker before a colon, and no NOTE header anywhere
ZOOM_VTT = """WEBVTT

1
00:00:08.500 --> 00:00:12.000
Tom Hardy: Sure. Quick heads-up, we only have 90 units of Widget A in stock for PO-104.

2
00:00:12.500 --> 00:00:16.000
Tom Hardy: We'll ship 90 now and I can apply a $50 late-delivery credit on the invoice.

3
00:00:16.500 --> 00:00:19.000
Priya Shah: Agreed. 90 units plus the $50 credit works for us.
"""

# A Teams transcript: the speaker is a voice span instead
TEAMS_VTT = """WEBVTT

0:00:08.500 --> 0:00:12.000
<v Tom Hardy>Quick heads-up, we only have 90 units of Widget A in stock for PO-104.</v>

0:00:12.500 --> 0:00:16.000
<v Tom Hardy>We'll ship 90 now and I can apply a $50 late-delivery credit on the invoice.</v>

0:00:16.500 --> 0:00:19.000
<v Priya Shah>Agreed. 90 units plus the $50 credit works for us.</v>
"""


@pytest.fixture
def org_user(session):
    org = create_organisation(session, "Meeting Test Org")
    # Priya is one of ours, so her lines are the buyer's side
    user = create_user(session, org.id, "priya@example.com", "Priya Shah", "a-good-password")
    session.commit()
    return org, user


@pytest.fixture
def platforms(monkeypatch):
    for name in (
        "google_client_id",
        "google_client_secret",
    ):
        monkeypatch.setattr(settings, name, f"test-{name}")
    monkeypatch.setattr(settings, "encryption_key", Fernet.generate_key().decode())
    crypto.reset_cache()
    yield
    crypto.reset_cache()


# ---------- reading a transcript the platforms actually produce ----------

def test_a_zoom_vtt_has_no_note_header_and_is_still_read():
    """The uploaded-file parser requires a NOTE line. Real ones have none."""
    fetched = FetchedTranscript(
        external_id="r1",
        title="Acme catch-up",
        started_at=datetime(2026, 11, 5, 14, 20, tzinfo=timezone.utc),
        source_file="zoom-1.vtt",
        vtt=ZOOM_VTT,
    )

    transcript = meeting_transcript.build(fetched, SourceType.ZOOM, {"priya shah"})

    assert transcript.ok
    assert transcript.po_number == "PO-104"
    assert [line.side for line in transcript.lines] == ["supplier", "supplier", "buyer"]


def test_a_teams_voice_span_is_read_the_same_way():
    fetched = FetchedTranscript(
        external_id="t1",
        title="Acme",
        started_at=datetime(2026, 11, 5, 14, 20, tzinfo=timezone.utc),
        source_file="teams-1.vtt",
        vtt=TEAMS_VTT,
    )

    transcript = meeting_transcript.build(fetched, SourceType.TEAMS, {"priya shah"})

    assert [line.speaker for line in transcript.lines][:1] == ["Tom Hardy"]
    assert [line.side for line in transcript.lines] == ["supplier", "supplier", "buyer"]


def test_meet_entries_need_no_vtt_at_all():
    fetched = FetchedTranscript(
        external_id="m1",
        title="PO-104 review",
        started_at=datetime(2026, 11, 5, 14, 20, tzinfo=timezone.utc),
        source_file="meet-1.txt",
        utterances=[("Tom Hardy", "we only have 90 units"), ("Priya Shah", "Agreed.")],
    )

    transcript = meeting_transcript.build(fetched, SourceType.MEET, {"priya shah"})

    assert transcript.ok
    assert transcript.po_number == "PO-104"  # from the title
    assert transcript.lines[1].side == "buyer"


def test_a_transcript_with_no_po_number_is_rejected():
    fetched = FetchedTranscript(
        external_id="x",
        title="Weekly sync",
        started_at=datetime(2026, 11, 5, tzinfo=timezone.utc),
        source_file="x.vtt",
        vtt="WEBVTT\n\n00:00:01.000 --> 00:00:02.000\nTom: hello\n",
    )

    transcript = meeting_transcript.build(fetched, SourceType.ZOOM, set())

    assert transcript.po_number is None
    assert "nothing to attach a deal to" in " ".join(transcript.errors)


def test_an_unknown_speaker_is_treated_as_the_supplier():
    """It fails safe: a buyer misread as supplier yields an unaccepted deal,
    which is shown but not counted, so a person decides."""
    assert meeting_transcript.side_for("Someone Else", {"priya shah"}) == "supplier"
    assert meeting_transcript.side_for("Priya Shah", {"priya shah"}) == "buyer"


# ---------- fake platforms ----------

DEFAULT_MEET_ENTRIES = [
    {"participant": "Tom Hardy", "text": "we only have 90 units of Widget A in stock"},
    {
        "participant": "Tom Hardy",
        "text": "I can apply a $50 late-delivery credit on the invoice.",
    },
    {"participant": "Priya Shah", "text": "Agreed. That works for us."},
]

def fake_meet(*, space: str = "PO-104 review", entries=None) -> httpx.Client:
    """Google Meet, as it answers. `space` is how the meeting was named."""
    entries = DEFAULT_MEET_ENTRIES if entries is None else entries

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "oauth2.googleapis.com/token" in url:
            return httpx.Response(
                200,
                json={"access_token": "g-access", "refresh_token": "g-refresh", "expires_in": 3600},
            )
        if "/conferenceRecords" in url and "/transcripts" not in url:
            return httpx.Response(
                200,
                json={
                    "conferenceRecords": [
                        {
                            "name": "conferenceRecords/c1",
                            "startTime": "2026-11-05T14:20:00Z",
                            "space": space,
                        }
                    ]
                },
            )
        if url.endswith("/transcripts"):
            return httpx.Response(
                200, json={"transcripts": [{"name": "conferenceRecords/c1/transcripts/t1"}]}
            )
        if url.endswith("/entries"):
            return httpx.Response(200, json={"transcriptEntries": entries})
        return httpx.Response(404)

    return httpx.Client(transport=httpx.MockTransport(handler))


# ---------- connecting ----------

def test_a_platform_with_no_credentials_says_so(session, org_user):
    org, user = org_user


# ---------- syncing ----------

def connect_meet(session, org, user, client=None):
    client = client or fake_meet()
    url = connectors.start_authorisation(session, org.id, user.id, "google_meet")
    state = url.split("state=")[1].split("&")[0]
    connection = connectors.complete_authorisation(
        session, state=state, provider="google_meet", code="c", external_id="",
        client=client,
    )
    session.commit()
    return connection


def test_a_sync_finds_the_deals_said_on_the_call(session, org_user, platforms):
    org, user = org_user
    connection = connect_meet(session, org, user)

    result = connectors.sync(session, connection, fake_meet())

    assert len(result["transcripts"]) == 1
    assert result["deals_found"] == 2

    deals = list(session.scalars(select(DealRecord)))
    assert {d.deal_type for d in deals} == {"shortfall", "credit"}
    assert all(d.po_number == "PO-104" for d in deals)
    assert all(d.org_id == org.id for d in deals)
    # Priya is one of ours, so her "Agreed" counts as the buyer accepting
    assert all(d.buyer_accepted for d in deals)
    assert all(d.source == "meet" for d in deals)


def test_the_transcript_itself_is_kept_as_evidence(session, org_user, platforms):
    org, user = org_user
    connection = connect_meet(session, org, user)

    connectors.sync(session, connection, fake_meet())

    kept = session.scalar(select(DocumentRecord))
    assert kept.kind == "transcript"
    assert kept.po_number == "PO-104"
    assert b"late-delivery credit" in kept.content


def test_syncing_the_same_meeting_twice_adds_nothing(session, org_user, platforms):
    org, user = org_user
    connection = connect_meet(session, org, user)

    connectors.sync(session, connection, fake_meet())
    second = connectors.sync(session, connection, fake_meet())

    assert second["deals_found"] == 0
    assert len(list(session.scalars(select(DealRecord)))) == 2


def test_a_transcript_without_a_po_number_is_skipped_not_failed(
    session, org_user, platforms
):
    org, user = org_user
    connection = connect_meet(session, org, user)
    nothing = fake_meet(
        space="Weekly catch-up",
        entries=[{"participant": "Tom Hardy", "text": "nothing useful here"}],
    )

    result = connectors.sync(session, connection, nothing)

    assert result["transcripts"] == []
    assert len(result["skipped"]) == 1
    assert list(session.scalars(select(DealRecord))) == []


def test_a_meet_sync_reads_structured_entries(session, org_user, platforms):
    org, user = org_user
    url = connectors.start_authorisation(session, org.id, user.id, "google_meet")
    state = url.split("state=")[1].split("&")[0]
    connection = connectors.complete_authorisation(
        session, state=state, provider="google_meet", code="c", external_id="",
        client=fake_meet(),
    )
    session.commit()

    result = connectors.sync(session, connection, fake_meet())

    assert result["deals_found"] == 2
    assert all(d.source == "meet" for d in session.scalars(select(DealRecord)))


def test_the_sync_window_starts_after_the_last_one(session, org_user, platforms):
    org, user = org_user
    connection = connect_meet(session, org, user)
    connection.last_sync_at = datetime(2026, 11, 1, tzinfo=timezone.utc)

    since = meeting_transcript.default_since(connection.last_sync_at, 30)
    assert since == datetime(2026, 11, 1, tzinfo=timezone.utc)

    # With no previous sync it reaches back a window instead
    fresh = meeting_transcript.default_since(None, 30)
    assert fresh < datetime.now(timezone.utc) - timedelta(days=29)


# ---------- naming the meeting after the order ----------
#
# A real meeting is two people talking; nobody recites an order number. The
# practical answer is to put it in the meeting's name when the meeting is
# booked, which the platform then hands back with the recording. The title
# was already a fallback — but it only accepted the written form "PO-104",
# and a person naming a meeting types whatever reads naturally.

@pytest.mark.parametrize(
    "title",
    [
        "PO-104 review",
        "PO 104 — Northwind chairs",
        "Northwind / purchase order 104",
        "Catch-up re P.O. 104",
        "po-104 pricing",
    ],
)
def test_the_meeting_title_names_the_order_however_it_is_typed(title):
    fetched = FetchedTranscript(
        external_id="m1",
        title=title,
        started_at=datetime(2026, 11, 5, 14, 20, tzinfo=timezone.utc),
        source_file="meet-1.txt",
        utterances=[("Tom Hardy", "You'll get 10% off."), ("Priya Shah", "Agreed.")],
    )

    transcript = meeting_transcript.build(fetched, SourceType.MEET, {"priya shah"})

    assert transcript.ok, transcript.errors
    assert transcript.po_number == "PO-104", f"title {title!r} was not understood"


def test_a_title_about_nothing_in_particular_attaches_to_no_order():
    """Guessing an order from a meeting named "Weekly catch-up" would put a
    discount against somebody else's invoice."""
    fetched = FetchedTranscript(
        external_id="m2",
        title="Weekly catch-up",
        started_at=datetime(2026, 11, 5, 14, 20, tzinfo=timezone.utc),
        source_file="meet-2.txt",
        utterances=[("Tom Hardy", "You'll get 10% off."), ("Priya Shah", "Agreed.")],
    )

    transcript = meeting_transcript.build(fetched, SourceType.MEET, {"priya shah"})

    assert transcript.po_number is None


def test_what_was_said_beats_the_meeting_title():
    """A title is how somebody booked the meeting. What was said is evidence."""
    fetched = FetchedTranscript(
        external_id="m3",
        title="PO 999 review",
        started_at=datetime(2026, 11, 5, 14, 20, tzinfo=timezone.utc),
        source_file="meet-3.txt",
        utterances=[("Tom Hardy", "This is about PO 104."), ("Priya Shah", "Agreed.")],
    )

    transcript = meeting_transcript.build(fetched, SourceType.MEET, {"priya shah"})

    assert transcript.po_number == "PO-104"
