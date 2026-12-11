"""Booking the supplier call, and the folder name everything downstream needs.

The meeting's topic is not a label. On a free plan the recording stays on the
host's computer, and the only thing that says which order it was about is the
name of the folder the platform wrote — which is the topic with a date and
time in front of it. Get the topic wrong and the watcher cannot tell what the
call was about, so it leaves the recording alone, and the promise made on it
never reaches an invoice. Nothing fails loudly; the money just walks.

So the first tests here are not about Zoom at all. They take the topic this
module builds, put it where the platform puts it, and read it back out with
the watcher's own parser.
"""

from datetime import datetime, timezone
from decimal import Decimal

import httpx
import pytest
from cryptography.fernet import Fernet
from sqlalchemy import select

from app.connectors.base import ConnectorError, NotOnThisPlan
from app.core.config import settings
from app.models.connection import OAuthStateRecord
from app.core import crypto
from app.models.audit_event import AuditEventRecord
from app.models.meeting import MeetingRecord
from app.models.purchase_order import PurchaseOrderRecord
from app.parsers.recording_folder import po_from_folder, vendor_from_folder
from app.services import connectors, po_meetings
from app.services.auth import create_organisation, create_user
from app.services.po_meetings import meeting_topic, safe_in_a_folder_name, schedule_call

WHEN = datetime(2026, 12, 15, 10, 0, tzinfo=timezone.utc)


# ---------- the folder name, which is the whole point ----------

def as_a_folder(topic: str) -> str:
    """Where the platform puts the topic: after its own date and time."""
    return f"2026-12-15 10.00.15 {topic}"


@pytest.mark.parametrize(
    "vendor",
    [
        "Acme Wholesale Supply",
        "O'Brien & Sons",
        "Nordwind Lieferungen GmbH",
        "Smith, Jones and Partners",
    ],
)
def test_the_order_and_the_supplier_come_back_out_of_the_folder_name(vendor):
    folder = as_a_folder(meeting_topic("PO-104", vendor))

    assert po_from_folder(folder) == "PO-104"
    assert vendor_from_folder(folder) == vendor


@pytest.mark.parametrize("forbidden", list('<>:"/\\|?*'))
def test_characters_a_folder_cannot_hold_never_reach_the_topic(forbidden):
    """What the platform does with these is undocumented, so they do not go in."""
    topic = meeting_topic("PO-104", f"Acme{forbidden}Supply")

    assert forbidden not in topic
    assert po_from_folder(as_a_folder(topic)) == "PO-104"


@pytest.mark.parametrize("ending", ["Acme Supply.", "Acme Supply ", "Acme Supply. "])
def test_a_topic_never_ends_in_a_dot_or_a_space(ending):
    """Zoom reports error 10485915 and records nothing at all when it does.

    Windows drops a trailing dot or space silently, so the path the platform
    then tries to write is not the one it meant to, and the recording — the
    only copy of the conversation — is never saved.
    """
    topic = meeting_topic("PO-104", ending)

    assert not topic.endswith(".")
    assert not topic.endswith(" ")


def test_a_very_long_supplier_name_loses_its_end_and_never_the_order_number():
    """Cut the wrong way round and the recording belongs to no order at all."""
    topic = meeting_topic("PO-104", "Wholesale " * 60)

    assert len(topic) <= po_meetings.TOPIC_LIMIT
    assert topic.startswith("PO-104 ")
    assert po_from_folder(as_a_folder(topic)) == "PO-104"


def test_runs_of_spaces_are_squeezed_out():
    """Two spaces in a folder name are one more thing that can differ."""
    assert safe_in_a_folder_name("Acme    Wholesale\tSupply") == "Acme Wholesale Supply"


# ---------- booking it ----------

@pytest.fixture
def org_user(session):
    org = create_organisation(session, "Meeting Test Org")
    user = create_user(session, org.id, "priya@example.com", "Priya Shah", "a-good-password")
    session.add(
        PurchaseOrderRecord(
            org_id=org.id,
            po_number="PO-104",
            vendor="Acme Wholesale Supply",
            item="Widget A",
            quantity=100,
            unit_price=Decimal("12.50"),
            total_amount=Decimal("1250.00"),
            status="Open",
            created_date=WHEN.date(),
        )
    )
    session.commit()
    return org, user


@pytest.fixture
def zoom_configured(monkeypatch):
    monkeypatch.setattr(settings, "zoom_client_id", "test-client-id")
    monkeypatch.setattr(settings, "zoom_client_secret", "test-client-secret")
    monkeypatch.setattr(
        settings, "zoom_redirect_uri", "https://tunnel.example.com/api/connectors/zoom/callback"
    )
    monkeypatch.setattr(settings, "encryption_key", Fernet.generate_key().decode())
    crypto.reset_cache()
    yield
    crypto.reset_cache()


def fake_zoom(
    *,
    seen: list | None = None,
    auto_recording: str = "local",
    recordings_status: int = 200,
    recordings_body: dict | None = None,
) -> httpx.Client:
    """A free-plan Zoom that echoes back the topic it was given."""

    def handler(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(request)
        url = str(request.url)

        if "zoom.us/oauth/token" in url:
            return httpx.Response(
                200,
                json={"access_token": "z-access", "refresh_token": "z-refresh", "expires_in": 3599},
            )
        if url.endswith("/users/me"):
            return httpx.Response(
                200, json={"id": "u-1", "email": "priya@example.com", "display_name": "Priya Shah"}
            )
        if url.endswith("/users/me/meetings"):
            import json as _json

            asked = _json.loads(request.content)
            return httpx.Response(
                201,
                json={
                    "id": 8812345678,
                    "topic": asked["topic"],          # Zoom keeps the topic it was sent
                    "join_url": "https://zoom.us/j/8812345678",
                    "start_url": "https://zoom.us/s/8812345678?zak=secret",
                    "settings": {"auto_recording": auto_recording},
                },
            )
        if "/users/me/recordings" in url:
            return httpx.Response(
                recordings_status, json=recordings_body or {"meetings": []}
            )
        return httpx.Response(404, json={})

    return httpx.Client(transport=httpx.MockTransport(handler))


def connect_zoom(session, org, user, client):
    connectors.start_authorisation(session, org.id, user.id, "zoom")
    state = session.scalars(select(OAuthStateRecord)).all()[-1].state
    connectors.complete_authorisation(
        session, state=state, provider="zoom", code="the-code", external_id="", client=client
    )
    session.commit()


def test_the_booked_call_is_named_after_the_order_and_the_supplier(
    session, org_user, zoom_configured
):
    org, user = org_user
    seen: list[httpx.Request] = []
    client = fake_zoom(seen=seen)
    connect_zoom(session, org, user, client)

    meeting, created = schedule_call(
        session, org_id=org.id, user_id=user.id, po_number="PO-104",
        starts_at=WHEN, client=client,
    )
    session.commit()

    assert created
    assert meeting.topic == "PO-104 Acme Wholesale Supply"
    assert meeting.join_url == "https://zoom.us/j/8812345678"
    # And the name survives the trip into a folder and back out
    assert po_from_folder(as_a_folder(meeting.topic)) == "PO-104"
    assert vendor_from_folder(as_a_folder(meeting.topic)) == "Acme Wholesale Supply"


def test_the_call_is_asked_to_record_itself_on_the_host_computer(
    session, org_user, zoom_configured
):
    """Nobody presses record, so a promise is never lost to a forgotten button."""
    import json as _json

    org, user = org_user
    seen: list[httpx.Request] = []
    client = fake_zoom(seen=seen)
    connect_zoom(session, org, user, client)

    schedule_call(session, org_id=org.id, user_id=user.id, po_number="PO-104", client=client)

    booking = [r for r in seen if str(r.url).endswith("/users/me/meetings")][-1]
    asked = _json.loads(booking.content)
    assert asked["settings"]["auto_recording"] == "local"
    assert asked["settings"]["join_before_host"] is True   # the supplier need not wait
    assert asked["type"] == 2                              # never the personal room


def test_what_zoom_agreed_to_is_stored_not_what_was_asked_for(
    session, org_user, zoom_configured
):
    """A free account cannot record to the cloud and says so only in the reply."""
    org, user = org_user
    client = fake_zoom(auto_recording="none")
    connect_zoom(session, org, user, client)

    meeting, _ = schedule_call(
        session, org_id=org.id, user_id=user.id, po_number="PO-104", client=client
    )

    assert meeting.auto_recording == "none"


def test_booking_the_same_order_twice_gives_back_the_one_link(
    session, org_user, zoom_configured
):
    """Two links would mean the supplier joined one and the recording was the other."""
    org, user = org_user
    seen: list[httpx.Request] = []
    client = fake_zoom(seen=seen)
    connect_zoom(session, org, user, client)

    first, created_first = schedule_call(
        session, org_id=org.id, user_id=user.id, po_number="PO-104", client=client
    )
    session.commit()
    second, created_second = schedule_call(
        session, org_id=org.id, user_id=user.id, po_number="PO-104", client=client
    )
    session.commit()

    assert created_first and not created_second
    assert first.id == second.id
    assert second.join_url == first.join_url
    bookings = [r for r in seen if str(r.url).endswith("/users/me/meetings")]
    assert len(bookings) == 1            # Zoom was asked once, not twice
    assert session.scalar(select(MeetingRecord.id).where(MeetingRecord.id != first.id)) is None


def test_an_order_nobody_here_has_cannot_be_booked(session, org_user, zoom_configured):
    org, user = org_user
    client = fake_zoom()
    connect_zoom(session, org, user, client)

    with pytest.raises(LookupError):
        schedule_call(session, org_id=org.id, user_id=user.id, po_number="PO-999", client=client)


def test_booking_without_zoom_connected_says_what_to_do(session, org_user):
    """Not a stack trace: the manager is told where to go and in what order."""
    org, user = org_user

    with pytest.raises(ConnectorError, match="Connections page"):
        schedule_call(session, org_id=org.id, user_id=user.id, po_number="PO-104")


def test_another_organisations_order_is_invisible_even_with_the_same_number(
    session, org_user, zoom_configured
):
    """Two customers both have a PO-104, and neither may see the other's call."""
    org, user = org_user
    client = fake_zoom()
    connect_zoom(session, org, user, client)
    schedule_call(session, org_id=org.id, user_id=user.id, po_number="PO-104", client=client)
    session.commit()

    stranger = create_organisation(session, "Somebody Else Ltd")
    session.commit()

    assert po_meetings.meeting_for(session, stranger.id, "PO-104") is None
    with pytest.raises(LookupError):
        schedule_call(session, org_id=stranger.id, user_id=None, po_number="PO-104", client=client)


def test_the_booking_is_written_into_the_audit_trail(session, org_user, zoom_configured):
    """Every decision this tool takes has to be answerable for afterwards."""
    org, user = org_user
    client = fake_zoom()
    connect_zoom(session, org, user, client)

    schedule_call(session, org_id=org.id, user_id=user.id, po_number="PO-104", client=client)
    session.commit()

    entry = session.scalars(
        select(AuditEventRecord).where(AuditEventRecord.event_type == "MEETING_BOOKED")
    ).one()
    assert entry.po_number == "PO-104"
    assert "PO-104 Acme Wholesale Supply" in entry.message
    assert entry.details["auto_recording"] == "local"


# ---------- a plan limit is not a broken connection ----------

# Word for word what Zoom answers a free account. The code is the part that
# matters: 4711 means "your token lacks this scope", not "your token is bad".
FREE_PLAN_ANSWER = {
    "code": 4711,
    "message": (
        "Invalid access token, does not contain scopes:"
        "[cloud_recording:read:list_user_recordings, "
        "cloud_recording:read:list_user_recordings:admin]."
    ),
}


def test_pressing_sync_on_a_free_plan_does_not_cost_the_manager_booking(
    session, org_user, zoom_configured
):
    """The failure that can never not happen must not disable what works.

    A free Zoom records on the host's own computer and never uploads, so
    listing cloud recordings fails every single time. Marking the connection
    broken for that would mean the first press of Sync quietly takes away
    the ability to book a call — and booking is what puts the order number
    in the recording's folder name, so the whole chain would stop.
    """
    org, user = org_user
    client = fake_zoom(recordings_status=400, recordings_body=FREE_PLAN_ANSWER)
    connect_zoom(session, org, user, client)
    connection = connectors.get_connection(session, org.id, "zoom")

    with pytest.raises(NotOnThisPlan, match="free plan"):
        connectors.sync(session, connection, client)

    assert connection.status == "connected"          # still usable
    assert "free plan" in (connection.last_sync_error or "")   # and says why

    meeting, created = schedule_call(
        session, org_id=org.id, user_id=user.id, po_number="PO-104", client=client
    )
    assert created
    assert meeting.topic == "PO-104 Acme Wholesale Supply"


def test_a_connection_that_really_is_broken_is_still_marked_broken(
    session, org_user, zoom_configured
):
    """The fix must not swallow the failures that do mean reconnect."""
    org, user = org_user
    good = fake_zoom()
    connect_zoom(session, org, user, good)
    connection = connectors.get_connection(session, org.id, "zoom")

    broken = fake_zoom(recordings_status=500, recordings_body={"message": "Zoom is unwell"})
    with pytest.raises(ConnectorError):
        connectors.sync(session, connection, broken)

    assert connection.status == "error"
