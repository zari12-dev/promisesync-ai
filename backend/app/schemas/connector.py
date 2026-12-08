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
    # Providers whose URLs contain the customer's own account ask for it first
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
