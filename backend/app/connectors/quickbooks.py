"""QuickBooks Online: OAuth 2.0 and reading purchase orders.

Everything that touches the network goes through an httpx client the caller can
supply, so the tests drive this with recorded Intuit responses instead of real
credentials.

Intuit's docs: the authorisation flow is OAuth 2.0 authorization code, and the
data is read with a SQL-like query against the Accounting API.
"""

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from urllib.parse import urlencode

import httpx

from app.connectors.base import (  # re-exported: callers import these from here
    EXPIRY_MARGIN,
    REQUEST_TIMEOUT,
    ConnectorError,
    TokenSet,
)
from app.core.config import settings
from app.schemas.purchase_order import PurchaseOrder, PurchaseOrderLine

__all__ = ["ConnectorError", "TokenSet", "EXPIRY_MARGIN", "REQUEST_TIMEOUT"]

PROVIDER = "quickbooks"
DISPLAY_NAME = "QuickBooks Online"

AUTHORIZE_URL = "https://appcenter.intuit.com/connect/oauth2"
TOKEN_URL = "https://oauth.platform.intuit.com/oauth2/v1/tokens/bearer"
REVOKE_URL = "https://developer.api.intuit.com/v2/oauth2/tokens/revoke"

API_BASE = {
    "sandbox": "https://sandbox-quickbooks.api.intuit.com",
    "production": "https://quickbooks.api.intuit.com",
}

# Read-only: this integration never writes back to the customer's books
SCOPE = "com.intuit.quickbooks.accounting"

# QuickBooks has one authorisation URL for everyone, so nothing is asked first
NEEDS_ACCOUNT_ID = False
ACCOUNT_ID_LABEL = ""
ACCOUNT_ID_HELP = ""

def api_base() -> str:
    return API_BASE.get(settings.quickbooks_environment, API_BASE["sandbox"])


def authorize_url(state: str, account_id: str = "") -> str:
    """Where to send the person so Intuit can ask them to approve us."""
    if not settings.quickbooks_configured:
        raise ConnectorError(
            "QuickBooks is not set up. Add QUICKBOOKS_CLIENT_ID and "
            "QUICKBOOKS_CLIENT_SECRET to backend/.env."
        )
    query = urlencode(
        {
            "client_id": settings.quickbooks_client_id,
            "response_type": "code",
            "scope": SCOPE,
            "redirect_uri": settings.quickbooks_redirect_uri,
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
            auth=(settings.quickbooks_client_id, settings.quickbooks_client_secret),
            headers={"Accept": "application/json"},
        )
    finally:
        if owned:
            client.close()

    if response.status_code != 200:
        raise ConnectorError(
            f"QuickBooks refused the token request ({response.status_code}). "
            "The client id, secret or redirect URI may not match the app at "
            "developer.intuit.com."
        )

    body = response.json()
    if "access_token" not in body or "refresh_token" not in body:
        raise ConnectorError("QuickBooks did not return a usable token.")

    expires_in = int(body.get("expires_in", 3600))
    return TokenSet(
        access_token=body["access_token"],
        refresh_token=body["refresh_token"],
        expires_at=datetime.now(timezone.utc) + timedelta(seconds=expires_in),
    )


def exchange_code(
    code: str, client: httpx.Client | None = None, account_id: str = ""
) -> TokenSet:
    """Turn the one-time code from the redirect into tokens."""
    return _token_request(
        {
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": settings.quickbooks_redirect_uri,
        },
        client,
    )


def refresh_tokens(
    refresh_token: str, client: httpx.Client | None = None, account_id: str = ""
) -> TokenSet:
    """Swap a refresh token for a new pair.

    Intuit rotates the refresh token, so the new one must be stored — keeping
    the old one means the connection dies at the next refresh.
    """
    return _token_request(
        {"grant_type": "refresh_token", "refresh_token": refresh_token}, client
    )


# ---------- reading purchase orders ----------

def _money(value) -> Decimal:
    try:
        return Decimal(str(value if value is not None else 0)).quantize(Decimal("0.01"))
    except (InvalidOperation, ValueError):
        return Decimal("0.00")


def _as_date(value: str | None) -> date:
    try:
        return datetime.strptime(str(value), "%Y-%m-%d").date()
    except (TypeError, ValueError):
        return datetime.now(timezone.utc).date()


def _first_item_line(raw: dict) -> dict:
    """The first line that actually describes goods.

    A QuickBooks purchase order can hold many lines, and subtotal and tax lines
    sit among them. Our PurchaseOrder carries one item, so the first real line
    is used for the description, quantity and unit price, while the order total
    still comes from the order itself.
    """
    for line in raw.get("Line", []) or []:
        detail = line.get("ItemBasedExpenseLineDetail") or line.get(
            "AccountBasedExpenseLineDetail"
        )
        if detail is not None:
            return {"line": line, "detail": detail}
    return {"line": {}, "detail": {}}


def _all_lines(raw: dict) -> list[PurchaseOrderLine]:
    """Every goods line of the order.

    Without these a shortfall on a multi-line order would be priced against the
    order's single summary price, which is simply the wrong number.
    """
    lines: list[PurchaseOrderLine] = []

    for entry in raw.get("Line", []) or []:
        detail = entry.get("ItemBasedExpenseLineDetail") or entry.get(
            "AccountBasedExpenseLineDetail"
        )
        if detail is None:
            continue  # a subtotal or tax line, not goods

        try:
            quantity = int(detail.get("Qty") or 1)
        except (TypeError, ValueError):
            quantity = 1

        amount = _money(entry.get("Amount", 0))
        lines.append(
            PurchaseOrderLine(
                description=str(
                    (detail.get("ItemRef") or {}).get("name")
                    or entry.get("Description")
                    or "Purchase order line"
                )[:300],
                quantity=max(quantity, 1),
                unit_price=_money(detail.get("UnitPrice", amount)),
                amount=amount,
            )
        )

    return lines


def to_purchase_order(raw: dict) -> PurchaseOrder | None:
    """One QuickBooks purchase order as our own schema, or None if unusable.

    A purchase order with no number cannot be matched to an invoice, so it is
    skipped rather than saved under a made-up identifier.
    """
    po_number = (raw.get("DocNumber") or "").strip()
    if not po_number:
        return None

    found = _first_item_line(raw)
    line, detail = found["line"], found["detail"]

    quantity = detail.get("Qty")
    try:
        quantity = int(quantity) if quantity is not None else 1
    except (TypeError, ValueError):
        quantity = 1
    quantity = max(quantity, 1)  # the schema requires a positive quantity

    unit_price = _money(detail.get("UnitPrice", line.get("Amount", 0)))
    total = _money(raw.get("TotalAmt", 0))

    item = (
        (detail.get("ItemRef") or {}).get("name")
        or line.get("Description")
        or "Purchase order line"
    )
    vendor = (raw.get("VendorRef") or {}).get("name") or "Unknown vendor"

    return PurchaseOrder(
        po_number=po_number,
        vendor=str(vendor)[:200],
        item=str(item)[:300],
        quantity=quantity,
        unit_price=unit_price,
        total_amount=total,
        status=str(raw.get("POStatus") or "Open")[:30],
        created_date=_as_date(raw.get("TxnDate")),
        lines=_all_lines(raw),
    )


def fetch_purchase_orders(
    access_token: str,
    realm_id: str,
    client: httpx.Client | None = None,
    page_size: int = 200,
) -> list[PurchaseOrder]:
    """Every purchase order in the connected company, a page at a time."""
    owned = client is None
    client = client or httpx.Client(timeout=REQUEST_TIMEOUT)

    orders: list[PurchaseOrder] = []
    start = 1

    try:
        while True:
            query = f"SELECT * FROM PurchaseOrder STARTPOSITION {start} MAXRESULTS {page_size}"
            response = client.get(
                f"{api_base()}/v3/company/{realm_id}/query",
                params={"query": query, "minorversion": "75"},
                headers={
                    "Authorization": f"Bearer {access_token}",
                    "Accept": "application/json",
                },
            )

            if response.status_code == 401:
                raise ConnectorError("QuickBooks rejected the token. Reconnect the company.")
            if response.status_code != 200:
                raise ConnectorError(
                    f"QuickBooks returned {response.status_code} when reading purchase orders."
                )

            batch = (response.json().get("QueryResponse") or {}).get("PurchaseOrder") or []
            for raw in batch:
                order = to_purchase_order(raw)
                if order is not None:
                    orders.append(order)

            if len(batch) < page_size:
                return orders
            start += page_size
    finally:
        if owned:
            client.close()
