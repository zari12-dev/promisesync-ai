"""What the connections page sends and receives."""

from datetime import datetime

from pydantic import BaseModel


class ConnectionOut(BaseModel):
    """One provider, and where this organisation stands with it."""

    provider: str
    display_name: str
    # Whether this server has credentials for the provider at all
    configured: bool
    # connected | disconnected | error
    status: str
    company_id: str | None = None
    # purchase_orders | transcripts
    capability: str = "purchase_orders"
    # redirect | client_credentials
    auth_style: str = "redirect"
    # True when the customer registers the integration in their own system and
    # supplies the client id and secret themselves
    needs_own_credentials: bool = False
    credentials_help: str = ""
    # Whether a pair has already been stored for them. The secret itself is
    # never returned by this API.
    has_credentials: bool = False
    # Providers whose URLs contain the customer's own account ask for it first
    # False where asking the provider for new data cannot succeed, so the UI
    # offers no button for it
    can_sync: bool = True
    needs_account_id: bool = False
    account_id_label: str = ""
    account_id_help: str = ""
    connected_at: datetime | None = None
    last_sync_at: datetime | None = None
    last_sync_error: str | None = None
    purchase_orders_synced: int = 0


class AuthorizeRequest(BaseModel):
    """Anything the provider needs before the handshake can start."""

    account_id: str = ""
    # Only for providers where the integration lives in the customer's own system
    client_id: str = ""
    client_secret: str = ""


class AuthorizeResponse(BaseModel):
    """Where to send the person to approve the connection.

    `connected` is true when there was nobody to send: a provider that
    authenticates as itself is already connected by the time this returns.
    """

    authorize_url: str
    connected: bool = False


class SyncResult(BaseModel):
    """What one sync brought in.

    Purchase order providers fill `saved`/`updated`; transcript providers fill
    `transcripts`, `skipped` and `deals_found`. Both fill `rematched`.
    """

    provider: str
    capability: str = "purchase_orders"
    saved: list[str] = []
    updated: list[str] = []
    transcripts: list[str] = []
    skipped: list[str] = []
    deals_found: int = 0
    rematched: list[str] = []
    connection: ConnectionOut
