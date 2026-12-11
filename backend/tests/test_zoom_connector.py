"""Zoom: the handshake, the account check, and booking a meeting.

Driven against a fake Zoom so the whole path is exercised without a network
or a real account. What these pin down is the part that is easy to get
quietly wrong: Zoom authenticates the *token* request with HTTP Basic rather
than form fields, it hands back a new refresh token every time, and it will
silently downgrade a recording setting it does not allow instead of refusing.
"""

import base64
import json
from datetime import datetime, timezone

import httpx
import pytest
from cryptography.fernet import Fernet
from sqlalchemy import select

from app.connectors import zoom
from app.connectors.base import ConnectorError
from app.core import crypto
from app.core.config import settings
from app.models.connection import ConnectionRecord, OAuthStateRecord
from app.services import connectors
from app.services.auth import create_organisation, create_user

WHEN = datetime(2026, 12, 15, 10, 0, tzinfo=timezone.utc)


@pytest.fixture
def org_user(session):
    org = create_organisation(session, "Zoom Test Org")
    user = create_user(session, org.id, "priya@example.com", "Priya Shah", "a-good-password")
    session.commit()
    return org, user


@pytest.fixture
def zoom_configured(monkeypatch):
    monkeypatch.setattr(settings, "zoom_client_id", "test-client-id")
    monkeypatch.setattr(settings, "zoom_client_secret", "test-client-secret")
    monkeypatch.setattr(
        settings,
        "zoom_redirect_uri",
        "https://tunnel.example.com/api/connectors/zoom/callback",
    )
    monkeypatch.setattr(settings, "encryption_key", Fernet.generate_key().decode())
    crypto.reset_cache()
    yield
    crypto.reset_cache()


def fake_zoom(
    *,
    seen: list[httpx.Request] | None = None,
    auto_recording: str = "local",
    meeting_status: int = 201,
    me_status: int = 200,
) -> httpx.Client:
    """A Zoom that behaves like the free-plan one: books meetings, no cloud."""

    def handler(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(request)
        url = str(request.url)

        if "zoom.us/oauth/token" in url:
            return httpx.Response(
                200,
                json={
                    "access_token": "z-access",
                    # Zoom issues a brand-new refresh token on every exchange
                    "refresh_token": "z-refresh-2",
                    "expires_in": 3599,
                },
            )
        if url.endswith("/users/me"):
            if me_status != 200:
                return httpx.Response(me_status, json={})
            return httpx.Response(
                200,
                json={"id": "u-1", "email": "priya@example.com", "display_name": "Priya Shah"},
            )
        if url.endswith("/users/me/meetings"):
            if meeting_status not in (200, 201):
                return httpx.Response(meeting_status, json={})
            return httpx.Response(
                201,
                json={
                    "id": 8812345678,
                    "topic": "PO-104 - Acme Wholesale Supply - PS-7F3K",
                    "join_url": "https://zoom.us/j/8812345678",
                    "start_url": "https://zoom.us/s/8812345678?zak=secret",
                    "settings": {"auto_recording": auto_recording},
                },
            )
        if "/users/me/recordings" in url:
            # A free account: the API answers, and there is nothing in it
            return httpx.Response(200, json={"meetings": []})

        return httpx.Response(404, json={})

    return httpx.Client(transport=httpx.MockTransport(handler))


# ---------- where we send the person ----------

def test_zoom_without_credentials_says_so_instead_of_building_a_broken_link():
    """A link built from an empty client id fails at Zoom with nothing to read."""
    with pytest.raises(ConnectorError, match="ZOOM_CLIENT_ID"):
        zoom.authorize_url("some-state")


def test_the_authorize_link_carries_the_three_things_zoom_checks(zoom_configured):
    url = zoom.authorize_url("state-abc")

    assert url.startswith("https://zoom.us/oauth/authorize?")
    assert "client_id=test-client-id" in url
    assert "state=state-abc" in url
    # Percent-encoded, because it is a URL inside a URL
    assert "redirect_uri=https%3A%2F%2Ftunnel.example.com%2Fapi%2Fconnectors%2Fzoom%2Fcallback" in url
    assert "response_type=code" in url


# ---------- the handshake ----------

def test_zoom_connects_by_redirect(session, org_user, zoom_configured):
    org, user = org_user

    url = connectors.start_authorisation(session, org.id, user.id, "zoom")
    session.commit()
    state = session.scalar(select(OAuthStateRecord)).state
    assert state in url

    connection = connectors.complete_authorisation(
        session, state=state, provider="zoom", code="the-code", external_id="",
        client=fake_zoom(),
    )
    session.commit()

    assert connection.status == "connected"
    assert connection.external_name == "Zoom"


def test_a_state_zoom_never_issued_is_refused(session, org_user, zoom_configured):
    """The callback is a redirect from Zoom, so the state is the only proof."""
    with pytest.raises(ConnectorError):
        connectors.complete_authorisation(
            session, state="not-a-real-state", provider="zoom", code="c",
            external_id="", client=fake_zoom(),
        )


def test_a_state_cannot_be_spent_twice(session, org_user, zoom_configured):
    """A replayed callback must not quietly re-connect the account."""
    org, user = org_user
    connectors.start_authorisation(session, org.id, user.id, "zoom")
    session.commit()
    state = session.scalar(select(OAuthStateRecord)).state

    connectors.complete_authorisation(
        session, state=state, provider="zoom", code="c", external_id="",
        client=fake_zoom(),
    )
    session.commit()

    with pytest.raises(ConnectorError):
        connectors.complete_authorisation(
            session, state=state, provider="zoom", code="c", external_id="",
            client=fake_zoom(),
        )


def test_the_tokens_are_never_written_down_in_plain_text(session, org_user, zoom_configured):
    """A copy of the database must not hand anybody the Zoom account."""
    org, user = org_user
    connectors.start_authorisation(session, org.id, user.id, "zoom")
    session.commit()
    state = session.scalar(select(OAuthStateRecord)).state

    connectors.complete_authorisation(
        session, state=state, provider="zoom", code="c", external_id="",
        client=fake_zoom(),
    )
    session.commit()

    stored = session.scalar(select(ConnectionRecord))
    assert "z-access" not in (stored.access_token or "")
    assert "z-refresh-2" not in (stored.refresh_token or "")
    assert crypto.decrypt(stored.access_token) == "z-access"


def test_zoom_authenticates_the_token_call_with_basic_auth(zoom_configured):
    """Zoom reads the client id and secret from the header, not the form.

    Sent as form fields the request comes back 401 with nothing explaining
    why, which is a long afternoon.
    """
    seen: list[httpx.Request] = []
    zoom.exchange_code("the-code", fake_zoom(seen=seen))

    request = seen[0]
    expected = base64.b64encode(b"test-client-id:test-client-secret").decode()
    assert request.headers["Authorization"] == f"Basic {expected}"
    assert b"client_secret" not in request.content


def test_a_refresh_keeps_the_new_refresh_token(zoom_configured):
    """Zoom rotates it: holding on to the old one locks the account out."""
    tokens = zoom.refresh_tokens("z-refresh-1", fake_zoom())

    assert tokens.access_token == "z-access"
    assert tokens.refresh_token == "z-refresh-2"
    assert tokens.expires_at > datetime.now(timezone.utc)


def test_a_token_zoom_refuses_is_explained_not_swallowed(zoom_configured):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"reason": "Invalid client"})

    with pytest.raises(ConnectorError, match="client id, secret"):
        zoom.exchange_code("c", httpx.Client(transport=httpx.MockTransport(handler)))


# ---------- who the token belongs to ----------

def test_get_me_names_the_host(zoom_configured):
    """The host's own email is what later ties a recording to the person."""
    me = zoom.get_me("z-access", fake_zoom())

    assert me["email"] == "priya@example.com"
    assert me["display_name"] == "Priya Shah"


def test_get_me_refused_names_the_scope_to_add(zoom_configured):
    """A 403 here means a missing scope, and only the person can add it."""
    with pytest.raises(ConnectorError, match="user:read:user"):
        zoom.get_me("z-access", fake_zoom(me_status=403))


# ---------- booking the meeting, which is the whole point ----------

def test_a_booked_meeting_carries_the_order_number_in_its_topic(zoom_configured):
    """The topic becomes the recording folder's name on the host's computer."""
    seen: list[httpx.Request] = []
    booked = zoom.create_meeting(
        "z-access",
        topic="PO-104 - Acme Wholesale Supply - PS-7F3K",
        start_time=WHEN,
        client=fake_zoom(seen=seen),
    )

    assert booked.meeting_id == "8812345678"
    assert booked.join_url == "https://zoom.us/j/8812345678"
    assert "PO-104" in booked.topic

    sent = json.loads(seen[0].read())
    assert sent["topic"] == "PO-104 - Acme Wholesale Supply - PS-7F3K"
    # A scheduled meeting, never the host's personal room: the personal room
    # names its folder after the person, and the order number is lost.
    assert sent["type"] == 2
    assert sent["settings"]["use_pmi"] is False
    assert sent["settings"]["auto_recording"] == "local"
    assert sent["start_time"] == "2026-12-15T10:00:00Z"


def test_what_zoom_agreed_to_is_reported_not_what_was_asked(zoom_configured):
    """Zoom downgrades a recording setting it will not allow, silently.

    Reporting the asked-for value would leave the watcher waiting for a
    recording that was never going to be made.
    """
    booked = zoom.create_meeting(
        "z-access", topic="PO-104", start_time=WHEN,
        client=fake_zoom(auto_recording="none"),
    )

    assert booked.auto_recording == "none"


def test_a_meeting_zoom_refuses_names_the_scope_to_add(zoom_configured):
    with pytest.raises(ConnectorError, match="meeting:write:meeting"):
        zoom.create_meeting(
            "z-access", topic="PO-104", start_time=WHEN,
            client=fake_zoom(meeting_status=403),
        )


# ---------- the paid path, on a free account ----------

def test_a_free_account_finds_no_transcripts_and_does_not_fail(zoom_configured):
    """The recording never reached Zoom, so the listing is simply empty."""
    assert zoom.fetch_transcripts("z-access", client=fake_zoom()) == []


# ---------- when Zoom says no, it says why ----------

# Word for word what Zoom answered this account on 2026-12-11. Zoom reports a
# missing scope as 400, not 403, which is why it was first read as a plain bad
# request and the sentence that said what to fix was thrown away.
REAL_4711 = {
    "code": 4711,
    "message": (
        "Invalid access token, does not contain scopes:"
        "[cloud_recording:read:list_user_recordings, "
        "cloud_recording:read:list_user_recordings:admin]."
    ),
}


def zoom_answering(status: int, body: dict) -> httpx.Client:
    return httpx.Client(
        transport=httpx.MockTransport(lambda request: httpx.Response(status, json=body))
    )


def test_a_missing_scope_is_read_from_zooms_own_words(zoom_configured):
    """400 + code 4711 is a missing scope, and the message names which one."""
    with pytest.raises(ConnectorError) as refused:
        zoom.fetch_transcripts("z-access", client=zoom_answering(400, REAL_4711))

    said = str(refused.value)
    assert "cloud_recording:read:list_user_recordings" in said
    # The admin variant belongs to somebody else's app, not ours
    assert ":admin" not in said
    # And the person is told this is not a fault on a free plan
    assert "free plan" in said


def test_an_unexplained_status_carries_zooms_sentence_along(zoom_configured):
    """'Zoom returned 400' on its own is what made this hard to diagnose."""
    with pytest.raises(ConnectorError, match="Meeting host does not exist"):
        zoom.fetch_transcripts(
            "z-access",
            client=zoom_answering(400, {"code": 1001, "message": "Meeting host does not exist."}),
        )


def test_get_me_names_the_scope_zoom_asked_for_not_a_guess(zoom_configured):
    with pytest.raises(ConnectorError, match="user:read:user:ultra"):
        zoom.get_me(
            "z-access",
            zoom_answering(400, {"code": 4711, "message": "scopes:[user:read:user:ultra]"}),
        )


def test_a_meeting_refused_for_a_scope_names_it_however_zoom_reports_it(zoom_configured):
    """403 and 400-with-4711 mean the same thing and must read the same.

    The scope here is deliberately not the one the code falls back to: Zoom
    renames scopes, and a message naming the scope we assumed rather than the
    one Zoom asked for sends the person to the wrong switch.
    """
    with pytest.raises(ConnectorError, match="meeting:write:meeting:renamed"):
        zoom.create_meeting(
            "z-access", topic="PO-104", start_time=WHEN,
            client=zoom_answering(
                400, {"code": 4711, "message": "scopes:[meeting:write:meeting:renamed]"}
            ),
        )


def test_a_refused_token_repeats_what_zoom_said(zoom_configured):
    with pytest.raises(ConnectorError, match="Invalid Grant"):
        zoom.exchange_code(
            "stale-code", zoom_answering(400, {"reason": "x", "message": "Invalid Grant"})
        )


def test_a_body_that_is_not_json_does_not_crash_the_error_path(zoom_configured):
    """An HTML error page from a proxy must still produce a readable message."""
    client = httpx.Client(
        transport=httpx.MockTransport(lambda r: httpx.Response(502, text="<html>Bad gateway</html>"))
    )
    with pytest.raises(ConnectorError, match="502"):
        zoom.fetch_transcripts("z-access", client=client)


def test_only_zooms_scope_code_means_a_missing_scope(zoom_configured):
    """A different fault whose wording happens to mention scopes is not one.

    Reading it as one would tell the person to add a scope they already have,
    and bury the actual reason Zoom refused.
    """
    with pytest.raises(ConnectorError) as refused:
        zoom.fetch_transcripts(
            "z-access",
            client=zoom_answering(
                400,
                {"code": 124, "message": "Access token is expired. scopes:[user:read:user]"},
            ),
        )

    said = str(refused.value)
    assert "Access token is expired" in said
    assert "Scopes tab" not in said
    assert "free plan" not in said
