"""What every ERP connector shares.

Each provider module exposes the same handful of names, so the service layer
never needs to know which system it is talking to:

    PROVIDER, DISPLAY_NAME, CAPABILITY, AUTH_STYLE, EXPIRY_MARGIN
    NEEDS_ACCOUNT_ID, ACCOUNT_ID_LABEL, ACCOUNT_ID_HELP
    authorize_url(state, account_id)                     -- AUTH_STYLE "redirect"
    exchange_code(code, client, account_id) -> TokenSet
    refresh_tokens(refresh_token, client, account_id) -> TokenSet

and then whichever its CAPABILITY calls for:

    PURCHASE_ORDERS: fetch_purchase_orders(token, account_id, client)
    TRANSCRIPTS:     fetch_transcripts(token, account_id, client, since)

**Two shapes of authorisation.** Most providers send the person to the provider
to approve us, and we swap the returned code for tokens — AUTH_STYLE "redirect".
Microsoft Teams cannot work that way: reading a meeting transcript needs an
*application* permission, which a user cannot consent to, so there is no person
to redirect. It authenticates as itself against a tenant an administrator has
already approved — AUTH_STYLE "client_credentials".
"""

from dataclasses import dataclass
from datetime import datetime, timedelta

# Refresh a little early, so a long sync cannot start on a token about to expire
EXPIRY_MARGIN = timedelta(minutes=5)

REQUEST_TIMEOUT = 30.0

# What a provider supplies
PURCHASE_ORDERS = "purchase_orders"
TRANSCRIPTS = "transcripts"

# How a connection is established
REDIRECT = "redirect"
CLIENT_CREDENTIALS = "client_credentials"

# How far back the first transcript sync reaches
FIRST_SYNC_DAYS = 30

# Most providers are registered once by us and every customer connects to that
# one app. A few cannot work that way — see Credentials below.
NEEDS_OWN_CREDENTIALS = False


class ConnectorError(RuntimeError):
    """Something the provider said no to, phrased for a person."""


class NotOnThisPlan(ConnectorError):
    """The account works; its plan does not stretch to this one thing.

    Kept apart from a broken connection because the remedy differs and so
    does the damage. A broken connection has to be reconnected. This one is
    perfectly good for everything else — and treating the two alike is how a
    free Zoom, which can *never* list cloud recordings, gets marked broken
    the first time anybody presses Sync, and then cannot book a meeting
    either. Booking is the one thing it could always do, and the thing the
    whole recording chain depends on.
    """


@dataclass
class TokenSet:
    access_token: str
    refresh_token: str
    expires_at: datetime


@dataclass
class FetchedTranscript:
    """One meeting's transcript, as the provider gave it.

    Deliberately not a parsed Transcript: the provider knows the metadata (who
    hosted, when, what it was called) and the parser knows how to read the
    words. Keeping them apart means a new platform only has to produce this.
    """

    external_id: str
    title: str
    started_at: datetime
    source_file: str
    # Either a WEBVTT body, or already-separated speaker lines
    vtt: str | None = None
    utterances: list[tuple[str, str]] | None = None  # (speaker, text)
    host_email: str = ""


@dataclass
class Credentials:
    """The client id and secret used to talk to a provider.

    For QuickBooks, Zoom, Meet and Teams these identify *our* app: one
    registration, and every customer connects their own account to it.

    NetSuite is different. An integration record lives inside a customer's own
    NetSuite account and yields credentials specific to that account, so each
    customer supplies their own pair. They are stored encrypted against that
    customer's connection, never in the server's .env.
    """

    client_id: str
    client_secret: str

    @property
    def usable(self) -> bool:
        return bool(self.client_id and self.client_secret)
