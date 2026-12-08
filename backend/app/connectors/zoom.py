"""Zoom: OAuth 2.0 and reading cloud-recording transcripts.

Transcripts only exist for meetings that were **recorded to the cloud** with
audio transcription switched on, which needs a Zoom Pro plan or above. On a
free account the API answers perfectly well and returns nothing, so a sync that
finds no transcripts is usually a plan or settings problem rather than a fault.

Zoom hands the transcript back as a WEBVTT file at a signed download URL, which
is why `fetch_transcripts` makes two calls per meeting.
"""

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
    TokenSet,
)
from app.core.config import settings

__all__ = ["ConnectorError", "TokenSet", "EXPIRY_MARGIN", "REQUEST_TIMEOUT"]

PROVIDER = "zoom"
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
        raise ConnectorError(
            f"Zoom refused the token request ({response.status_code}). Check the "
            "client id, secret and that the redirect URI matches the app exactly."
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
                if response.status_code == 403:
                    raise ConnectorError(
                        "Zoom refused the request. The app needs the cloud-recording "
                        "read scopes, and the account needs a plan that includes "
                        "cloud recording."
                    )
                if response.status_code != 200:
                    raise ConnectorError(
                        f"Zoom returned {response.status_code} when listing recordings."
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
