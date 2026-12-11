"""Connect an organisation to an ERP, and pull its purchase orders in."""

from fastapi import APIRouter, Depends, Query
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session

from app.api.deps import current_user
from app.api.errors import ERROR_RESPONSES, api_error
from app.connectors.base import CLIENT_CREDENTIALS, ConnectorError
from app.core.config import settings
from app.core.database import get_session
from app.models.user import UserRecord
from app.schemas.connector import (
    AuthorizeRequest,
    AuthorizeResponse,
    ConnectionOut,
    SyncResult,
)
from app.services import connectors

router = APIRouter(prefix="/connectors", tags=["connectors"], responses=ERROR_RESPONSES)


def as_connection_out(provider: str, record=None) -> ConnectionOut:
    module = connectors.provider_module(provider)
    can_sync = getattr(module, "CAN_SYNC", True)
    # A provider that cannot sync has no current sync result, only an old one
    # from before it was known that syncing could never work — and with the
    # button gone there is now no way left to clear it. Reporting it would
    # leave a healthy connection reading as broken forever.
    syncing = record is not None and can_sync
    return ConnectionOut(
        provider=provider,
        display_name=module.DISPLAY_NAME,
        configured=connectors.is_configured(provider),
        status=record.status if record else "disconnected",
        company_id=record.external_id if record else None,
        capability=connectors.capability(provider),
        needs_own_credentials=connectors.needs_own_credentials(provider),
        credentials_help=getattr(module, "CREDENTIALS_HELP", ""),
        has_credentials=bool(record.client_id) if record else False,
        auth_style=connectors.auth_style(provider),
        can_sync=can_sync,
        needs_account_id=getattr(module, "NEEDS_ACCOUNT_ID", False),
        account_id_label=getattr(module, "ACCOUNT_ID_LABEL", ""),
        account_id_help=getattr(module, "ACCOUNT_ID_HELP", ""),
        connected_at=record.connected_at if record else None,
        last_sync_at=record.last_sync_at if syncing else None,
        last_sync_error=record.last_sync_error if syncing else None,
        purchase_orders_synced=record.purchase_orders_synced if record else 0,
    )


@router.get("", response_model=list[ConnectionOut], dependencies=[Depends(current_user)])
def list_connectors(
    session: Session = Depends(get_session),
    user: UserRecord = Depends(current_user),
) -> list[ConnectionOut]:
    """Every provider this build supports, and where your organisation stands."""
    existing = {c.provider: c for c in connectors.list_connections(session, user.org_id)}
    return [
        as_connection_out(provider, existing.get(provider))
        for provider in connectors.PROVIDERS
    ]


@router.post(
    "/{provider}/authorize",
    response_model=AuthorizeResponse,
    dependencies=[Depends(current_user)],
)
def authorize(
    provider: str,
    body: AuthorizeRequest | None = None,
    session: Session = Depends(get_session),
    user: UserRecord = Depends(current_user),
) -> AuthorizeResponse:
    """Where to send the person so the provider can ask them to approve us.

    A provider that authenticates as itself has nobody to send anywhere, so it
    is connected here and now instead, and no URL comes back.
    """
    account_id = (body.account_id if body else "") or ""

    if connectors.auth_style(provider) == CLIENT_CREDENTIALS:
        try:
            connectors.connect_with_credentials(
                session, user.org_id, user.id, provider, account_id
            )
        except ConnectorError as error:
            raise api_error(400, "CONNECTOR_UNAVAILABLE", str(error)) from error
        session.commit()
        return AuthorizeResponse(authorize_url="", connected=True)

    try:
        url = connectors.start_authorisation(
            session,
            user.org_id,
            user.id,
            provider,
            account_id=account_id,
            client_id=(body.client_id if body else "") or "",
            client_secret=(body.client_secret if body else "") or "",
        )
    except ConnectorError as error:
        raise api_error(400, "CONNECTOR_UNAVAILABLE", str(error)) from error

    session.commit()
    return AuthorizeResponse(authorize_url=url)


@router.get("/{provider}/callback", include_in_schema=False)
def callback(
    provider: str,
    code: str | None = Query(default=None),
    state: str | None = Query(default=None),
    realmId: str | None = Query(default=None),  # noqa: N803 — Intuit names it this
    error: str | None = Query(default=None),
    session: Session = Depends(get_session),
) -> RedirectResponse:
    """Where the provider sends the browser back to.

    This is a redirect from the provider, not a call from our own page, so the
    single-use `state` is what says which organisation it belongs to — nothing
    else in the request is trusted. The person is then returned to the app with
    the outcome in the query string.
    """
    back = f"{settings.frontend_origin.split(',')[0].strip()}/connections"

    if error:
        return RedirectResponse(f"{back}?error={error}", status_code=303)
    if not code or not state:
        return RedirectResponse(f"{back}?error=missing_code", status_code=303)

    try:
        connectors.complete_authorisation(
            session, state=state, provider=provider, code=code, external_id=realmId or ""
        )
        session.commit()
    except ConnectorError as problem:
        session.rollback()
        return RedirectResponse(f"{back}?error={problem}", status_code=303)

    return RedirectResponse(f"{back}?connected={provider}", status_code=303)


@router.post(
    "/{provider}/sync", response_model=SyncResult, dependencies=[Depends(current_user)]
)
def sync(
    provider: str,
    session: Session = Depends(get_session),
    user: UserRecord = Depends(current_user),
) -> SyncResult:
    """Pull purchase orders in now, and re-check the invoices they affect."""
    module = connectors.provider_module(provider)
    if not getattr(module, "CAN_SYNC", True):
        # Hiding the button is not enough. The request that broke a working
        # Zoom connection and left it unable to book a meeting was a plain
        # POST to this path, and anything that reaches it — a stale page, a
        # retry, a script — would do the same again.
        raise api_error(
            409,
            "NOTHING_TO_SYNC",
            f"{module.DISPLAY_NAME} has nothing to pull in. "
            "Recordings stay on the computer that made them.",
        )

    connection = connectors.get_connection(session, user.org_id, provider)
    if connection is None or connection.status == "disconnected":
        raise api_error(409, "NOT_CONNECTED", "Connect that system first.")

    try:
        result = connectors.sync(session, connection)
    except ConnectorError as error:
        raise api_error(502, "SYNC_FAILED", str(error)) from error

    return SyncResult(
        provider=provider,
        capability=connectors.capability(provider),
        saved=result.get("saved", []),
        updated=result.get("updated", []),
        transcripts=result.get("transcripts", []),
        skipped=result.get("skipped", []),
        deals_found=result.get("deals_found", 0),
        rematched=result.get("rematched", []),
        connection=as_connection_out(provider, connection),
    )


@router.delete(
    "/{provider}", response_model=ConnectionOut, dependencies=[Depends(current_user)]
)
def disconnect(
    provider: str,
    session: Session = Depends(get_session),
    user: UserRecord = Depends(current_user),
) -> ConnectionOut:
    """Forget the tokens. Purchase orders already pulled in are kept."""
    connection = connectors.get_connection(session, user.org_id, provider)
    if connection is None:
        raise api_error(404, "NOT_CONNECTED", "That system was never connected.")

    connectors.disconnect(session, connection)
    session.commit()
    return as_connection_out(provider, connection)
