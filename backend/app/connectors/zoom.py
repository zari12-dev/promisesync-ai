"""Zoom: OAuth 2.0, booking a meeting, and reading cloud transcripts.

**What this connector is actually for.** On a free Zoom plan the recording
never leaves the host's computer, so there is no transcript for us to fetch.
What the API still gives us, free, is the ability to *create* the meeting —
and that is what matters, because the topic we set becomes the name of the
folder Zoom writes the recording into. Without it a recording is named after
whoever hosted it and belongs to no order at all; with it the folder carries
the order number, and the watcher on that computer can match the two.

`fetch_transcripts` is the paid path and is kept for accounts that have it:
transcripts exist only for meetings recorded **to the cloud** with audio
transcription on, which needs Zoom Pro or above. On a free account the API
answers perfectly well and returns nothing, so a sync that finds no
transcripts is a plan or settings matter rather than a fault.

Zoom hands a cloud transcript back as a WEBVTT file at a signed download URL,
which is why `fetch_transcripts` makes two calls per meeting.
"""

import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode

import httpx

from app.connectors.base import (  # re-exported: callers import these from here
    CLIENT_CREDENTIALS,  # noqa: F401
    EXPIRY_MARGIN,
    FIRST_SYNC_DAYS,
    REDIRECT,
    REQUEST_TIMEOUT,
    TRANSCRIPTS,
    ConnectorError,
    FetchedTranscript,
    NotOnThisPlan,
    TokenSet,
)
from app.core.config import settings

__all__ = ["ConnectorError", "TokenSet", "EXPIRY_MARGIN", "REQUEST_TIMEOUT"]

PROVIDER = "zoom"

# **Why Zoom has no "Sync now".**
# Pressing it asks Zoom for cloud recordings, which a free plan never has and
# never will: the recording stays on the host's own computer. So the button
# could not succeed even in principle, and every press answered with a scope
# error that read like a broken connection. What this connection is actually
# for is booking the call and naming it after the order, which happens when
# the manager creates the link — not on a schedule. A button that cannot work
# teaches people to distrust the ones that can.
CAN_SYNC = False
DISPLAY_NAME = "Zoom"
CAPABILITY = TRANSCRIPTS
AUTH_STYLE = REDIRECT

NEEDS_ACCOUNT_ID = False
ACCOUNT_ID_LABEL = ""
ACCOUNT_ID_HELP = ""

AUTHORIZE_URL = "https://zoom.us/oauth/authorize"
TOKEN_URL = "https://zoom.us/oauth/token"
API_BASE = "https://api.zoom.us/v2"

# Zoom's recordings listing refuses a range longer than a month
MAX_RANGE_DAYS = 30


# Zoom reports a missing scope as 400 with this code, not as 403. Reading it
# as a plain bad request throws away the one sentence that says what to fix.
MISSING_SCOPE = 4711

SCOPE_LIST = re.compile(r"scopes:\s*\[([^\]]*)\]", re.IGNORECASE)


def _zoom_said(response: httpx.Response) -> str:
    """Zoom's own explanation, or an empty string if it gave none.

    Worth the trouble: every unexplained status this connector has produced
    in practice had a perfectly clear sentence sitting in the body.
    """
    try:
        body = response.json()
    except ValueError:
        return response.text.strip()[:200]
    if isinstance(body, dict):
        return str(body.get("message") or body.get("error_description") or "").strip()
    return ""


def _scopes_missing(response: httpx.Response) -> list[str]:
    """Which scopes Zoom says the token lacks, when that is what is wrong."""
    try:
        body = response.json()
    except ValueError:
        return []
    if not isinstance(body, dict) or body.get("code") != MISSING_SCOPE:
        return []
    found = SCOPE_LIST.search(str(body.get("message") or ""))
    if not found:
        return []
    # Zoom lists the admin variant beside the user one; only the first is ours
    return [part.strip() for part in found.group(1).split(",") if part.strip()]


def configured() -> bool:
    return bool(settings.zoom_client_id and settings.zoom_client_secret)


def authorize_url(state: str, account_id: str = "") -> str:
    if not configured():
        raise ConnectorError(
            "Zoom is not set up. Add ZOOM_CLIENT_ID and ZOOM_CLIENT_SECRET to "
            "backend/.env."
        )
    query = urlencode(
        {
            "response_type": "code",
            "client_id": settings.zoom_client_id,
            "redirect_uri": settings.zoom_redirect_uri,
            "state": state,
        }
    )
    return f"{AUTHORIZE_URL}?{query}"


def _token_request(data: dict[str, str], client: httpx.Client | None = None) -> TokenSet:
    owned = client is None
    client = client or httpx.Client(timeout=REQUEST_TIMEOUT)
    try:
        response = client.post(
            TOKEN_URL,
            data=data,
            auth=(settings.zoom_client_id, settings.zoom_client_secret),
            headers={"Accept": "application/json"},
        )
    finally:
        if owned:
            client.close()

    if response.status_code != 200:
        said = _zoom_said(response)
        raise ConnectorError(
            f"Zoom refused the token request ({response.status_code}). Check the "
            "client id, secret and that the redirect URI matches the app exactly."
            + (f" Zoom said: {said}" if said else "")
        )

    body = response.json()
    if "access_token" not in body:
        raise ConnectorError("Zoom did not return a usable token.")

    return TokenSet(
        access_token=body["access_token"],
        # Zoom rotates the refresh token on every refresh
        refresh_token=body.get("refresh_token", ""),
        expires_at=datetime.now(timezone.utc)
        + timedelta(seconds=int(body.get("expires_in", 3600))),
    )


def exchange_code(
    code: str, client: httpx.Client | None = None, account_id: str = ""
) -> TokenSet:
    return _token_request(
        {
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": settings.zoom_redirect_uri,
        },
        client,
    )


def refresh_tokens(
    refresh_token: str, client: httpx.Client | None = None, account_id: str = ""
) -> TokenSet:
    return _token_request(
        {"grant_type": "refresh_token", "refresh_token": refresh_token}, client
    )


def _windows(since: datetime, until: datetime) -> list[tuple[str, str]]:
    """Zoom will not list more than a month at a time, so walk it in steps."""
    spans: list[tuple[str, str]] = []
    start = since
    while start < until:
        end = min(start + timedelta(days=MAX_RANGE_DAYS), until)
        spans.append((start.strftime("%Y-%m-%d"), end.strftime("%Y-%m-%d")))
        start = end + timedelta(days=1)
    return spans or [(since.strftime("%Y-%m-%d"), until.strftime("%Y-%m-%d"))]


def fetch_transcripts(
    access_token: str,
    account_id: str = "",
    client: httpx.Client | None = None,
    since: datetime | None = None,
) -> list[FetchedTranscript]:
    """Every cloud-recording transcript since `since`."""
    owned = client is None
    client = client or httpx.Client(timeout=REQUEST_TIMEOUT)

    until = datetime.now(timezone.utc)
    since = since or (until - timedelta(days=FIRST_SYNC_DAYS))
    headers = {"Authorization": f"Bearer {access_token}", "Accept": "application/json"}

    found: list[FetchedTranscript] = []

    try:
        for start, end in _windows(since, until):
            page_token = ""
            while True:
                params = {"from": start, "to": end, "page_size": 100}
                if page_token:
                    params["next_page_token"] = page_token

                response = client.get(
                    f"{API_BASE}/users/me/recordings", params=params, headers=headers
                )
                if response.status_code == 401:
                    raise ConnectorError("Zoom rejected the token. Reconnect the account.")

                missing = _scopes_missing(response)
                if missing or response.status_code == 403:
                    # Nothing is broken here on a free account: the recording
                    # never went to Zoom's cloud, so there was never a
                    # transcript to list. Booking the meeting, which is what
                    # the connection is really for, is unaffected.
                    needed = missing[0] if missing else "cloud_recording:read:list_user_recordings"
                    raise NotOnThisPlan(
                        f"Zoom will not list cloud recordings: the app is missing the "
                        f"'{needed}' scope. This only matters on a paid plan — a free "
                        "plan records on the host's own computer and never uploads, so "
                        "there is nothing here to read. Scheduling calls still works."
                    )
                if response.status_code != 200:
                    raise ConnectorError(
                        f"Zoom returned {response.status_code} when listing recordings"
                        + (f": {_zoom_said(response)}" if _zoom_said(response) else ".")
                    )

                body = response.json()
                for meeting in body.get("meetings", []) or []:
                    found.extend(_transcripts_of(meeting, client, headers))

                page_token = body.get("next_page_token") or ""
                if not page_token:
                    break

        return found
    finally:
        if owned:
            client.close()


def _transcripts_of(meeting: dict, client: httpx.Client, headers: dict) -> list[FetchedTranscript]:
    """Download the transcript files attached to one recorded meeting."""
    out: list[FetchedTranscript] = []

    for recording in meeting.get("recording_files", []) or []:
        if (recording.get("file_type") or "").upper() != "TRANSCRIPT":
            continue

        url = recording.get("download_url")
        if not url:
            continue

        # The download URL is signed but still wants the bearer token
        file_response = client.get(url, headers=headers)
        if file_response.status_code != 200:
            continue  # a recording still processing; the next sync will catch it

        started = meeting.get("start_time") or recording.get("recording_start") or ""
        try:
            started_at = datetime.fromisoformat(started.replace("Z", "+00:00"))
        except ValueError:
            started_at = datetime.now(timezone.utc)

        out.append(
            FetchedTranscript(
                external_id=str(recording.get("id") or meeting.get("uuid") or ""),
                title=str(meeting.get("topic") or "Zoom meeting"),
                started_at=started_at,
                source_file=f"zoom-{meeting.get('id', 'meeting')}-{recording.get('id', '')}.vtt",
                vtt=file_response.text,
                host_email=str(meeting.get("host_email") or ""),
            )
        )

    return out


# A scheduled meeting, as Zoom made it.
@dataclass(frozen=True)
class ScheduledMeeting:
    meeting_id: str
    topic: str
    join_url: str
    start_url: str
    start_time: datetime
    auto_recording: str     # what Zoom actually agreed to, not what we asked


def create_meeting(
    access_token: str,
    *,
    topic: str,
    start_time: datetime,
    minutes: int = 30,
    agenda: str = "",
    client: httpx.Client | None = None,
) -> ScheduledMeeting:
    """Book a meeting whose recording can be traced back to its order.

    Two settings here are not decoration.

    `type: 2` is a scheduled meeting with an ID of its own. The tempting
    alternative, the host's Personal Meeting Room, names its recording folder
    after the person rather than the meeting — "Ana Reyes Personal Meeting
    Room" — and the topic, which is the only place the order number lives, is
    lost. The recording would then belong to no order at all.

    `auto_recording` asks Zoom to start recording without anybody pressing a
    button, because a meeting nobody remembered to record is a meeting whose
    promises are gone. A free account cannot record to the cloud and Zoom
    quietly downgrades "cloud" to "none", so this asks for a local recording,
    which every plan allows. What Zoom agreed to comes back in the result:
    callers must read it rather than assume.
    """
    owned = client or httpx.Client(timeout=REQUEST_TIMEOUT)
    try:
        response = owned.post(
            f"{API_BASE}/users/me/meetings",
            headers={"Authorization": f"Bearer {access_token}"},
            json={
                "topic": topic,
                "type": 2,                       # scheduled, never the personal room
                "start_time": start_time.astimezone(timezone.utc).strftime(
                    "%Y-%m-%dT%H:%M:%SZ"
                ),
                "duration": minutes,
                "timezone": "UTC",
                "agenda": agenda,
                "settings": {
                    "auto_recording": "local",
                    "use_pmi": False,            # belt and braces: never the PMI
                    "join_before_host": True,    # the supplier need not wait
                },
            },
        )
    except httpx.HTTPError as error:
        raise ConnectorError(f"Zoom could not be reached: {error}") from error
    finally:
        if client is None:
            owned.close()

    if response.status_code == 401:
        raise ConnectorError("Zoom rejected the sign-in. Reconnect Zoom and try again.")
    missing = _scopes_missing(response)
    if missing or response.status_code == 403:
        needed = missing[0] if missing else "meeting:write:meeting"
        raise ConnectorError(
            "Zoom refused to create the meeting. The app needs the "
            f"'{needed}' scope, added in the Zoom app's Scopes tab. "
            "(Zoom's older name for it, 'meeting:write', is not offered to new "
            "apps.) After adding it, disconnect Zoom here and connect again: an "
            "existing connection keeps the permissions it was granted."
        )
    if response.status_code not in (200, 201):
        said = _zoom_said(response)
        raise ConnectorError(
            f"Zoom returned {response.status_code} when creating the meeting"
            + (f": {said}" if said else ".")
        )

    body = response.json()
    settings_back = body.get("settings") or {}
    return ScheduledMeeting(
        meeting_id=str(body.get("id") or ""),
        topic=str(body.get("topic") or topic),
        join_url=str(body.get("join_url") or ""),
        start_url=str(body.get("start_url") or ""),
        start_time=start_time,
        auto_recording=str(settings_back.get("auto_recording") or "none"),
    )


def get_me(access_token: str, client: httpx.Client | None = None) -> dict:
    """Who this token belongs to, as Zoom knows them.

    Called right after a code is exchanged, for two reasons that a token on
    its own cannot give. It proves the token actually opens the API rather
    than merely having been issued — a connection that looks established and
    fails on first use is the worst kind. And it returns the host's own email
    and display name, which is what later lets a recording's speaker be
    matched to the person who booked the meeting.
    """
    owned = client is None
    client = client or httpx.Client(timeout=REQUEST_TIMEOUT)
    try:
        response = client.get(
            f"{API_BASE}/users/me",
            headers={
                "Authorization": f"Bearer {access_token}",
                "Accept": "application/json",
            },
        )
    except httpx.HTTPError as error:
        raise ConnectorError(f"Zoom could not be reached: {error}") from error
    finally:
        if owned:
            client.close()

    if response.status_code == 401:
        raise ConnectorError("Zoom rejected the token. Reconnect the account.")
    missing = _scopes_missing(response)
    if missing or response.status_code == 403:
        needed = missing[0] if missing else "user:read:user"
        raise ConnectorError(
            "Zoom refused to say who the token belongs to. The app needs the "
            f"'{needed}' scope, added in the Zoom app's Scopes tab. After "
            "adding it, disconnect Zoom here and connect again: an existing "
            "connection keeps the permissions it was granted."
        )
    if response.status_code != 200:
        said = _zoom_said(response)
        raise ConnectorError(
            f"Zoom returned {response.status_code} reading the account"
            + (f": {said}" if said else ".")
        )

    return response.json()
