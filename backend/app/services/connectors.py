"""Connecting an organisation to an ERP, and pulling its purchase orders in.

The provider modules in app/connectors know how to talk to each system. This
layer owns the database side: storing tokens encrypted, refreshing them before
they expire, and feeding what comes back through the same save-and-rematch path
as a CSV upload, so an order means the same thing however it arrived.
"""

import secrets
from datetime import datetime, timedelta, timezone

import httpx
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.connectors import google_meet, quickbooks, zoom
from app.connectors.base import (
    CLIENT_CREDENTIALS,
    Credentials,
    FIRST_SYNC_DAYS,
    PURCHASE_ORDERS,
    TRANSCRIPTS,
    ConnectorError,
    NotOnThisPlan,
    TokenSet,
)
from app.core.config import settings
from app.core.crypto import decrypt, encrypt
from app.models.connection import ConnectionRecord, OAuthStateRecord
from app.schemas.audit import AuditEventType
from app.services.ingest import log_event, rematch_for_po_numbers, upsert_purchase_orders

PROVIDERS = {
    quickbooks.PROVIDER: quickbooks,
    google_meet.PROVIDER: google_meet,
    zoom.PROVIDER: zoom,
}


def capability(provider: str) -> str:
    """What this provider supplies: purchase orders, or transcripts."""
    return getattr(provider_module(provider), "CAPABILITY", PURCHASE_ORDERS)


def auth_style(provider: str) -> str:
    return getattr(provider_module(provider), "AUTH_STYLE", "redirect")

STATE_TTL = timedelta(minutes=15)


def provider_module(provider: str):
    module = PROVIDERS.get(provider)
    if module is None:
        raise ConnectorError(f"There is no connector for {provider!r}.")
    return module


def needs_own_credentials(provider: str) -> bool:
    """Whether the customer supplies the client id and secret, not the server."""
    return getattr(provider_module(provider), "NEEDS_OWN_CREDENTIALS", False)


def credentials_of(connection: ConnectionRecord | None) -> Credentials | None:
    """The customer's own credentials for this connection, if it has any."""
    if connection is None or not connection.client_id:
        return None
    client_id = decrypt(connection.client_id) or ""
    client_secret = decrypt(connection.client_secret or "") or ""
    return Credentials(client_id, client_secret)


def _store_credentials(
    connection: ConnectionRecord, client_id: str, client_secret: str
) -> None:
    """Keep the customer's pair encrypted, exactly like their tokens."""
    if client_id:
        connection.client_id = encrypt(client_id.strip())
    if client_secret:
        connection.client_secret = encrypt(client_secret.strip())


def is_configured(provider: str) -> bool:
    """Whether this deployment has credentials for the provider."""
    if provider == quickbooks.PROVIDER:
        return settings.quickbooks_configured
    if provider == google_meet.PROVIDER:
        return settings.google_configured
    if provider == zoom.PROVIDER:
        return settings.zoom_configured
    return False


def get_connection(session: Session, org_id: int, provider: str) -> ConnectionRecord | None:
    return session.scalar(
        select(ConnectionRecord).where(
            ConnectionRecord.org_id == org_id, ConnectionRecord.provider == provider
        )
    )


def list_connections(session: Session, org_id: int) -> list[ConnectionRecord]:
    return list(
        session.scalars(
            select(ConnectionRecord)
            .where(ConnectionRecord.org_id == org_id)
            .order_by(ConnectionRecord.provider)
        )
    )


# ---------- the authorisation handshake ----------

def start_authorisation(
    session: Session,
    org_id: int,
    user_id: int,
    provider: str,
    account_id: str = "",
    client_id: str = "",
    client_secret: str = "",
) -> str:
    """Create a single-use state and return where to send the person.

    Some providers put the customer's own account into every URL, so for those
    the account id has to be known before the handshake can start at all.
    """
    module = provider_module(provider)
    account_id = (account_id or "").strip()

    if getattr(module, "NEEDS_ACCOUNT_ID", False) and not account_id:
        raise ConnectorError(f"{module.ACCOUNT_ID_LABEL} is required.")

    own = needs_own_credentials(provider)

    if own and not (client_id.strip() and client_secret.strip()):
        # Allowed only when the server holds a fallback pair, e.g. a partner setup
        if not getattr(module, "configured", lambda: False)():
            raise ConnectorError(
                f"{module.DISPLAY_NAME} needs the client id and secret from an "
                "integration record created inside your own account."
            )

    if not own and not is_configured(provider):
        raise ConnectorError(
            f"{module.DISPLAY_NAME} is not set up on this server. "
            "The client id and secret have to be in backend/.env first."
        )

    # Clear out handshakes this organisation never finished
    session.execute(
        delete(OAuthStateRecord).where(
            OAuthStateRecord.org_id == org_id,
            OAuthStateRecord.provider == provider,
        )
    )

    credentials = None
    if own:
        # The callback has to exchange the code with the same pair, so the
        # connection is created now and the credentials kept on it
        connection = get_connection(session, org_id, provider)
        if connection is None:
            connection = ConnectionRecord(
                org_id=org_id, provider=provider, status="disconnected"
            )
            session.add(connection)
        _store_credentials(connection, client_id, client_secret)
        session.flush()
        credentials = credentials_of(connection)

    state = secrets.token_urlsafe(32)
    session.add(
        OAuthStateRecord(
            state=state,
            org_id=org_id,
            provider=provider,
            user_id=user_id,
            account_id=account_id or None,
            expires_at=datetime.now(timezone.utc) + STATE_TTL,
        )
    )
    session.flush()

    if own:
        return module.authorize_url(state, account_id, credentials)
    return module.authorize_url(state, account_id)


def connect_with_credentials(
    session: Session,
    org_id: int,
    user_id: int,
    provider: str,
    account_id: str,
    client: httpx.Client | None = None,
) -> ConnectionRecord:
    """Connect a provider that authenticates as itself rather than as a person.

    Microsoft Teams works this way: a transcript needs an application
    permission, which no user can consent to, so there is no consent screen to
    send anyone to. Asking for a token is therefore the test — if it succeeds,
    an administrator has already granted consent in Azure.
    """
    module = provider_module(provider)
    if not is_configured(provider):
        raise ConnectorError(
            f"{module.DISPLAY_NAME} is not set up on this server. "
            "The client id and secret have to be in backend/.env first."
        )
    if not (account_id or "").strip():
        raise ConnectorError(f"{module.ACCOUNT_ID_LABEL} is required.")

    tokens = module.request_token(account_id.strip(), client)

    connection = get_connection(session, org_id, provider)
    if connection is None:
        connection = ConnectionRecord(org_id=org_id, provider=provider)
        session.add(connection)

    connection.status = "connected"
    connection.external_id = account_id.strip()
    connection.external_name = module.DISPLAY_NAME
    connection.connected_by_user_id = user_id
    connection.connected_at = datetime.now(timezone.utc)
    connection.last_sync_error = None
    _store_tokens(connection, tokens)

    session.flush()
    log_event(
        session,
        org_id,
        AuditEventType.CONNECTOR_CONNECTED,
        f"{module.DISPLAY_NAME} connected for tenant {account_id.strip()}.",
        details={"provider": provider, "tenant": account_id.strip()},
    )
    return connection


def claim_state(session: Session, state: str, provider: str) -> OAuthStateRecord:
    """Look up a handshake and mark it used. Single use, and it expires."""
    record = session.scalar(select(OAuthStateRecord).where(OAuthStateRecord.state == state))

    if record is None or record.provider != provider:
        raise ConnectorError("That authorisation request is not one we started.")
    if record.used_at is not None:
        raise ConnectorError("That authorisation link has already been used.")

    expires_at = record.expires_at
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    if expires_at <= datetime.now(timezone.utc):
        raise ConnectorError("That authorisation request has expired. Start again.")

    record.used_at = datetime.now(timezone.utc)
    return record


def _store_tokens(connection: ConnectionRecord, tokens: TokenSet) -> None:
    connection.access_token = encrypt(tokens.access_token)
    connection.refresh_token = encrypt(tokens.refresh_token)
    connection.access_expires_at = tokens.expires_at


def complete_authorisation(
    session: Session,
    state: str,
    provider: str,
    code: str,
    external_id: str,
    client: httpx.Client | None = None,
) -> ConnectionRecord:
    """Finish the handshake: swap the code for tokens and save the connection."""
    module = provider_module(provider)
    handshake = claim_state(session, state, provider)

    # The account the handshake was started for, not anything in the redirect
    account_id = handshake.account_id or ""

    connection = get_connection(session, handshake.org_id, provider)
    if needs_own_credentials(provider):
        tokens = module.exchange_code(
            code, client, account_id, credentials_of(connection)
        )
    else:
        tokens = module.exchange_code(code, client, account_id)

    if connection is None:
        connection = ConnectionRecord(org_id=handshake.org_id, provider=provider)
        session.add(connection)

    connection.status = "connected"
    connection.external_id = external_id or account_id or connection.external_id
    connection.external_name = module.DISPLAY_NAME
    connection.connected_by_user_id = handshake.user_id
    connection.connected_at = datetime.now(timezone.utc)
    connection.last_sync_error = None
    _store_tokens(connection, tokens)

    session.flush()
    log_event(
        session,
        handshake.org_id,
        AuditEventType.CONNECTOR_CONNECTED,
        f"{module.DISPLAY_NAME} connected.",
        details={"provider": provider, "company": str(external_id or "")},
    )
    return connection


def disconnect(session: Session, connection: ConnectionRecord) -> None:
    """Forget the tokens. The purchase orders already pulled in are kept."""
    module = provider_module(connection.provider)

    connection.status = "disconnected"
    connection.access_token = None
    connection.refresh_token = None
    # Their integration's credentials go as well: we keep nothing we do not need
    connection.client_id = None
    connection.client_secret = None
    connection.access_expires_at = None
    connection.last_sync_error = None

    log_event(
        session,
        connection.org_id,
        AuditEventType.CONNECTOR_CONNECTED,
        f"{module.DISPLAY_NAME} disconnected.",
        details={"provider": connection.provider, "status": "disconnected"},
    )


# ---------- keeping the token usable ----------

def usable_access_token(
    session: Session, connection: ConnectionRecord, client: httpx.Client | None = None
) -> str:
    """A token that is good right now, refreshing it first if it is not."""
    module = provider_module(connection.provider)

    needs_refresh_token = auth_style(connection.provider) != CLIENT_CREDENTIALS
    if connection.status != "connected" or (
        needs_refresh_token and not connection.refresh_token
    ):
        raise ConnectorError(f"{module.DISPLAY_NAME} is not connected.")

    expires_at = connection.access_expires_at
    if expires_at is not None and expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)

    still_good = (
        connection.access_token
        and expires_at is not None
        and expires_at - module.EXPIRY_MARGIN > datetime.now(timezone.utc)
    )
    if still_good:
        token = decrypt(connection.access_token)
        if token:
            return token

    if auth_style(connection.provider) == CLIENT_CREDENTIALS:
        # No refresh token exists in this flow; ask for a fresh access token
        tokens = module.request_token(connection.external_id or "", client)
        _store_tokens(connection, tokens)
        session.flush()
        return tokens.access_token

    refresh = decrypt(connection.refresh_token)
    if not refresh:
        connection.status = "error"
        connection.last_sync_error = (
            "The stored token could not be read. This happens when ENCRYPTION_KEY "
            "changes. Reconnect the company."
        )
        raise ConnectorError(connection.last_sync_error)

    # Intuit rotates the refresh token, so the new one must replace the old
    if needs_own_credentials(connection.provider):
        tokens = module.refresh_tokens(
            refresh, client, connection.external_id or "", credentials_of(connection)
        )
    else:
        tokens = module.refresh_tokens(refresh, client, connection.external_id or "")
    _store_tokens(connection, tokens)
    session.flush()
    return tokens.access_token


# ---------- pulling purchase orders in ----------

def sync(
    session: Session, connection: ConnectionRecord, client: httpx.Client | None = None
) -> dict:
    """Pull whatever this provider supplies, and re-check what it affects."""
    if capability(connection.provider) == TRANSCRIPTS:
        return sync_transcripts(session, connection, client)
    return sync_purchase_orders(session, connection, client)


def sync_transcripts(
    session: Session, connection: ConnectionRecord, client: httpx.Client | None = None
) -> dict:
    """Read meeting transcripts and extract the deals promised in them."""
    from app.services import transcripts as transcript_service

    module = provider_module(connection.provider)
    try:
        token = usable_access_token(session, connection, client)
        return transcript_service.sync_transcripts(
            session, connection, module, token, client
        )
    except NotOnThisPlan as limit:
        # The account is sound and the token works. Writing "error" here
        # would take away booking, which is the one thing that does work.
        connection.last_sync_error = str(limit)
        session.commit()
        raise
    except ConnectorError as error:
        connection.status = "error"
        connection.last_sync_error = str(error)
        session.commit()
        raise


def sync_purchase_orders(
    session: Session, connection: ConnectionRecord, client: httpx.Client | None = None
) -> dict:
    """Read every purchase order from the provider and re-match what changed."""
    module = provider_module(connection.provider)

    try:
        token = usable_access_token(session, connection, client)
        orders = module.fetch_purchase_orders(token, connection.external_id or "", client)
    except NotOnThisPlan as limit:
        # The account is sound and the token works. Writing "error" here
        # would take away booking, which is the one thing that does work.
        connection.last_sync_error = str(limit)
        session.commit()
        raise
    except ConnectorError as error:
        connection.status = "error"
        connection.last_sync_error = str(error)
        session.commit()
        raise

    saved, updated = upsert_purchase_orders(session, connection.org_id, orders)
    rematched = rematch_for_po_numbers(session, connection.org_id, set(saved + updated))

    connection.status = "connected"
    connection.last_sync_at = datetime.now(timezone.utc)
    connection.last_sync_error = None
    connection.purchase_orders_synced = len(saved) + len(updated)

    log_event(
        session,
        connection.org_id,
        AuditEventType.CONNECTOR_SYNCED,
        f"{module.DISPLAY_NAME} sync: {len(saved)} new purchase order(s), "
        f"{len(updated)} updated, {len(rematched)} invoice(s) re-checked.",
        details={
            "provider": connection.provider,
            "new": str(len(saved)),
            "updated": str(len(updated)),
            "rematched": ", ".join(rematched),
        },
    )
    session.commit()

    return {"saved": saved, "updated": updated, "rematched": rematched}
