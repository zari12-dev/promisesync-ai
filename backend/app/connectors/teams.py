"""Microsoft Teams: reading meeting transcripts through Microsoft Graph.

**This one does not redirect anybody.** Reading a Teams transcript needs the
Graph permission `OnlineMeetingTranscript.Read.All`, which exists only as an
*application* permission — a user cannot consent to it, so there is no person
to send to a consent screen. The app authenticates as itself against a tenant,
using the client-credentials grant, and the tenant's administrator grants
consent once in Azure.

There is a second step that catches almost everyone: consent alone is not
enough. A Teams administrator must also create an **application access policy**
in PowerShell and grant it, otherwise Graph answers 403 even though the
permission is shown as granted:

    New-CsApplicationAccessPolicy -Identity PromiseSync -AppIds "<client-id>"
    Grant-CsApplicationAccessPolicy -PolicyName PromiseSync -Global

Because there is no refresh token in this flow, a new access token is simply
requested whenever the old one is close to expiring.
"""

from datetime import datetime, timedelta, timezone

import httpx

from app.connectors.base import (  # re-exported: callers import these from here
    CLIENT_CREDENTIALS,
    EXPIRY_MARGIN,
    FIRST_SYNC_DAYS,
    REQUEST_TIMEOUT,
    TRANSCRIPTS,
    ConnectorError,
    FetchedTranscript,
    TokenSet,
)
from app.core.config import settings

__all__ = ["ConnectorError", "TokenSet", "EXPIRY_MARGIN", "REQUEST_TIMEOUT"]

PROVIDER = "teams"
DISPLAY_NAME = "Microsoft Teams"
CAPABILITY = TRANSCRIPTS
AUTH_STYLE = CLIENT_CREDENTIALS

NEEDS_ACCOUNT_ID = True
ACCOUNT_ID_LABEL = "Microsoft tenant ID"
ACCOUNT_ID_HELP = (
    "In Azure: Microsoft Entra ID → Overview → Tenant ID. A Teams administrator "
    "must have granted admin consent and created an application access policy."
)

GRAPH = "https://graph.microsoft.com/v1.0"
SCOPE = "https://graph.microsoft.com/.default"


def configured() -> bool:
    return bool(settings.teams_client_id and settings.teams_client_secret)


def token_endpoint(tenant_id: str) -> str:
    tenant = (tenant_id or "").strip()
    if not tenant:
        raise ConnectorError("A Microsoft tenant ID is required.")
    return f"https://login.microsoftonline.com/{tenant}/oauth2/v2.0/token"


def authorize_url(state: str, account_id: str = "") -> str:
    """Never used: this provider has nobody to redirect."""
    raise ConnectorError(
        "Microsoft Teams is connected by an administrator in Azure, not by "
        "approving a link. Enter your tenant ID instead."
    )


def request_token(tenant_id: str, client: httpx.Client | None = None) -> TokenSet:
    """Get an application token for this tenant.

    Also how the connection is first established: if this succeeds, consent and
    the access policy are in place.
    """
    if not configured():
        raise ConnectorError(
            "Microsoft Teams is not set up. Add TEAMS_CLIENT_ID and "
            "TEAMS_CLIENT_SECRET to backend/.env."
        )

    owned = client is None
    client = client or httpx.Client(timeout=REQUEST_TIMEOUT)
    try:
        response = client.post(
            token_endpoint(tenant_id),
            data={
                "grant_type": "client_credentials",
                "client_id": settings.teams_client_id,
                "client_secret": settings.teams_client_secret,
                "scope": SCOPE,
            },
            headers={"Accept": "application/json"},
        )
    finally:
        if owned:
            client.close()

    if response.status_code != 200:
        raise ConnectorError(
            f"Microsoft refused the token request ({response.status_code}). Check the "
            "tenant ID, the client id and secret, and that an administrator has "
            "granted admin consent for OnlineMeetingTranscript.Read.All."
        )

    body = response.json()
    if "access_token" not in body:
        raise ConnectorError("Microsoft did not return a usable token.")

    return TokenSet(
        access_token=body["access_token"],
        refresh_token="",  # client credentials has none: ask again instead
        expires_at=datetime.now(timezone.utc)
        + timedelta(seconds=int(body.get("expires_in", 3600))),
    )


def exchange_code(
    code: str, client: httpx.Client | None = None, account_id: str = ""
) -> TokenSet:
    return request_token(account_id, client)


def refresh_tokens(
    refresh_token: str, client: httpx.Client | None = None, account_id: str = ""
) -> TokenSet:
    """No refresh token exists, so a fresh one is simply requested."""
    return request_token(account_id, client)


def _get(client: httpx.Client, url: str, headers: dict, params: dict | None = None):
    response = client.get(url, headers=headers, params=params or {})
    if response.status_code == 401:
        raise ConnectorError("Microsoft rejected the token. Reconnect the tenant.")
    if response.status_code == 403:
        raise ConnectorError(
            "Microsoft refused the request. Admin consent alone is not enough for "
            "transcripts: a Teams administrator must also create and grant an "
            "application access policy for this app."
        )
    if response.status_code == 404:
        return None
    if response.status_code != 200:
        raise ConnectorError(f"Microsoft returned {response.status_code} reading transcripts.")
    return response


def fetch_transcripts(
    access_token: str,
    account_id: str = "",
    client: httpx.Client | None = None,
    since: datetime | None = None,
) -> list[FetchedTranscript]:
    """Every Teams transcript created since `since`, across the tenant's users."""
    owned = client is None
    client = client or httpx.Client(timeout=REQUEST_TIMEOUT)

    since = since or (datetime.now(timezone.utc) - timedelta(days=FIRST_SYNC_DAYS))
    headers = {"Authorization": f"Bearer {access_token}", "Accept": "application/json"}
    stamp = since.strftime("%Y-%m-%dT%H:%M:%S.000Z")
    found: list[FetchedTranscript] = []

    try:
        users = _get(client, f"{GRAPH}/users", headers, {"$select": "id,mail,displayName"})
        if users is None:
            return found

        for user in users.json().get("value", []) or []:
            listing = _get(
                client,
                f"{GRAPH}/users/{user['id']}/onlineMeetings/getAllTranscripts",
                headers,
                {"$filter": f"createdDateTime gt {stamp}"},
            )
            if listing is None:
                continue  # this user has no meetings, which Graph reports as 404

            for transcript in listing.json().get("value", []) or []:
                # The content is a separate call, and VTT must be asked for
                content = client.get(
                    f"{GRAPH}/users/{user['id']}/onlineMeetings/"
                    f"{transcript['meetingId']}/transcripts/{transcript['id']}/content",
                    headers={**headers, "Accept": "text/vtt"},
                    params={"$format": "text/vtt"},
                )
                if content.status_code != 200 or not content.text.strip():
                    continue

                created = transcript.get("createdDateTime") or ""
                try:
                    started_at = datetime.fromisoformat(created.replace("Z", "+00:00"))
                except ValueError:
                    started_at = datetime.now(timezone.utc)

                found.append(
                    FetchedTranscript(
                        external_id=str(transcript["id"]),
                        title=str(transcript.get("meetingOrganizer") or "Teams meeting"),
                        started_at=started_at,
                        source_file=f"teams-{transcript['id'][:12]}.vtt",
                        vtt=content.text,
                        host_email=str(user.get("mail") or ""),
                    )
                )

        return found
    finally:
        if owned:
            client.close()
