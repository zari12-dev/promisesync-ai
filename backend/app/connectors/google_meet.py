"""Google Meet: OAuth 2.0 and reading conference transcripts.

Meet does not hand back a file. The API returns the transcript as structured
entries — participant, text, timing — which is tidier than VTT: there is no
speaker line to parse out, so `utterances` is filled directly.

Transcripts only exist when the meeting was recorded with transcription on,
which needs a Workspace plan that includes it. A sync that finds nothing is
usually that rather than a fault.
"""

from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode

import httpx

from app.connectors.base import (  # re-exported: callers import these from here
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

PROVIDER = "google_meet"
DISPLAY_NAME = "Google Meet"
CAPABILITY = TRANSCRIPTS
AUTH_STYLE = REDIRECT

NEEDS_ACCOUNT_ID = False
ACCOUNT_ID_LABEL = ""
ACCOUNT_ID_HELP = ""

AUTHORIZE_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
API_BASE = "https://meet.googleapis.com/v2"

SCOPE = " ".join(
    [
        "https://www.googleapis.com/auth/meetings.space.readonly",
        "https://www.googleapis.com/auth/userinfo.email",
    ]
)


def configured() -> bool:
    return bool(settings.google_client_id and settings.google_client_secret)


def authorize_url(state: str, account_id: str = "") -> str:
    if not configured():
        raise ConnectorError(
            "Google Meet is not set up. Add GOOGLE_CLIENT_ID and "
            "GOOGLE_CLIENT_SECRET to backend/.env."
        )
    query = urlencode(
        {
            "response_type": "code",
            "client_id": settings.google_client_id,
            "redirect_uri": settings.google_redirect_uri,
            "scope": SCOPE,
            "state": state,
            # Google only returns a refresh token when both are asked for
            "access_type": "offline",
            "prompt": "consent",
        }
    )
    return f"{AUTHORIZE_URL}?{query}"


def _token_request(data: dict[str, str], client: httpx.Client | None = None) -> TokenSet:
    owned = client is None
    client = client or httpx.Client(timeout=REQUEST_TIMEOUT)
    try:
        response = client.post(
            TOKEN_URL,
            data={
                **data,
                "client_id": settings.google_client_id,
                "client_secret": settings.google_client_secret,
            },
            headers={"Accept": "application/json"},
        )
    finally:
        if owned:
            client.close()

    if response.status_code != 200:
        raise ConnectorError(
            f"Google refused the token request ({response.status_code}). Check the "
            "client id, secret and that the redirect URI matches the OAuth client."
        )

    body = response.json()
    if "access_token" not in body:
        raise ConnectorError("Google did not return a usable token.")

    return TokenSet(
        access_token=body["access_token"],
        # Google omits the refresh token on a refresh; the old one stays valid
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
            "redirect_uri": settings.google_redirect_uri,
        },
        client,
    )


def refresh_tokens(
    refresh_token: str, client: httpx.Client | None = None, account_id: str = ""
) -> TokenSet:
    tokens = _token_request(
        {"grant_type": "refresh_token", "refresh_token": refresh_token}, client
    )
    # Keep the one we already hold, since Google does not send it back
    if not tokens.refresh_token:
        tokens.refresh_token = refresh_token
    return tokens


def _get(client: httpx.Client, url: str, headers: dict, params: dict | None = None) -> dict:
    response = client.get(url, headers=headers, params=params or {})
    if response.status_code == 401:
        raise ConnectorError("Google rejected the token. Reconnect the account.")
    if response.status_code == 403:
        raise ConnectorError(
            "Google refused the request. The Meet API must be enabled and the "
            "Workspace plan must include meeting transcripts."
        )
    if response.status_code != 200:
        raise ConnectorError(f"Google returned {response.status_code} reading transcripts.")
    return response.json()


def fetch_transcripts(
    access_token: str,
    account_id: str = "",
    client: httpx.Client | None = None,
    since: datetime | None = None,
) -> list[FetchedTranscript]:
    """Every Meet transcript since `since`."""
    owned = client is None
    client = client or httpx.Client(timeout=REQUEST_TIMEOUT)

    since = since or (datetime.now(timezone.utc) - timedelta(days=FIRST_SYNC_DAYS))
    headers = {"Authorization": f"Bearer {access_token}", "Accept": "application/json"}
    found: list[FetchedTranscript] = []

    try:
        records = _get(
            client,
            f"{API_BASE}/conferenceRecords",
            headers,
            {"filter": f'start_time > "{since.strftime("%Y-%m-%dT%H:%M:%S.000Z")}"'},
        )

        for record in records.get("conferenceRecords", []) or []:
            name = record.get("name")
            if not name:
                continue

            transcripts = _get(client, f"{API_BASE}/{name}/transcripts", headers)
            for transcript in transcripts.get("transcripts", []) or []:
                entries = _get(
                    client, f"{API_BASE}/{transcript['name']}/entries", headers
                )
                utterances = [
                    (
                        str(entry.get("participant") or "Unknown speaker"),
                        str(entry.get("text") or ""),
                    )
                    for entry in entries.get("transcriptEntries", []) or []
                    if entry.get("text")
                ]
                if not utterances:
                    continue

                started = record.get("startTime") or ""
                try:
                    started_at = datetime.fromisoformat(started.replace("Z", "+00:00"))
                except ValueError:
                    started_at = datetime.now(timezone.utc)

                found.append(
                    FetchedTranscript(
                        external_id=str(transcript["name"]),
                        title=str(record.get("space") or "Google Meet"),
                        started_at=started_at,
                        source_file=f"meet-{name.split('/')[-1]}.txt",
                        utterances=utterances,
                    )
                )

        return found
    finally:
        if owned:
            client.close()
