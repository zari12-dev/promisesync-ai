"""NetSuite: OAuth 2.0 and reading purchase orders with SuiteQL.

Two things make NetSuite different from QuickBooks:

* **Every URL contains the customer's own account id.** There is no single
  authorisation endpoint, so the account id has to be known before the
  handshake can even start — that is what NEEDS_ACCOUNT_ID below is for.
* **There is no purchase-order endpoint shaped like ours.** Orders are read
  with SuiteQL, a SQL dialect over NetSuite's tables, so the mapping lives in
  the query rather than in a JSON shape.

The account id appears in two different spellings. `1234567_SB1` is how
NetSuite writes it in the interface; the host name wants `1234567-sb1`.
`host_account` does that conversion so callers never have to think about it.
"""

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from urllib.parse import urlencode

import httpx

from app.connectors.base import (  # re-exported: callers import these from here
    EXPIRY_MARGIN,
    Credentials,
    REQUEST_TIMEOUT,
    ConnectorError,
    TokenSet,
)
from app.core.config import settings
from app.schemas.purchase_order import PurchaseOrder, PurchaseOrderLine

__all__ = ["ConnectorError", "TokenSet", "EXPIRY_MARGIN", "REQUEST_TIMEOUT"]

PROVIDER = "netsuite"
DISPLAY_NAME = "NetSuite"

# Unlike QuickBooks, the customer must tell us which account to talk to
# A NetSuite integration record lives inside the customer's own account, so the
# client id and secret belong to them — unlike every other provider here, where
# one registration of ours serves everybody.
NEEDS_OWN_CREDENTIALS = True
CREDENTIALS_HELP = (
    "In NetSuite: Setup → Integration → Manage Integrations → New. Tick OAuth 2.0 "
    "and Authorization code grant. The client id and secret are shown once."
)

NEEDS_ACCOUNT_ID = True
ACCOUNT_ID_LABEL = "NetSuite account ID"
ACCOUNT_ID_HELP = (
    "In NetSuite: Setup → Company → Company Information → Account ID. "
    "It looks like 1234567, or 1234567_SB1 for a sandbox."
)

SCOPE = "rest_webservices"

# How many purchase order lines to read per request
PAGE_SIZE = 500


def host_account(account_id: str) -> str:
    """The account id as a host name wants it: lowercase, underscores to hyphens."""
    cleaned = (account_id or "").strip().lower().replace("_", "-")
    if not cleaned:
        raise ConnectorError("A NetSuite account ID is required.")
    if not all(part.isalnum() for part in cleaned.split("-") if part):
        raise ConnectorError(f"{account_id!r} does not look like a NetSuite account ID.")
    return cleaned


def authorize_endpoint(account_id: str) -> str:
    return f"https://{host_account(account_id)}.app.netsuite.com/app/login/oauth2/authorize.nl"


def token_endpoint(account_id: str) -> str:
    return (
        f"https://{host_account(account_id)}.suitetalk.api.netsuite.com"
        "/services/rest/auth/oauth2/v1/token"
    )


def suiteql_endpoint(account_id: str) -> str:
    return (
        f"https://{host_account(account_id)}.suitetalk.api.netsuite.com"
        "/services/rest/query/v1/suiteql"
    )


def server_credentials() -> Credentials:
    """The fallback pair from .env, for a single-account or partner setup."""
    return Credentials(settings.netsuite_client_id, settings.netsuite_client_secret)


def configured() -> bool:
    """Whether the *server* has a pair. A customer can supply their own instead."""
    return server_credentials().usable


def _resolve(credentials: Credentials | None) -> Credentials:
    pair = credentials or server_credentials()
    if not pair.usable:
        raise ConnectorError(
            "NetSuite needs the client id and secret from an integration record "
            "created inside your own NetSuite account."
        )
    return pair


def authorize_url(
    state: str, account_id: str = "", credentials: Credentials | None = None
) -> str:
    """Where to send the person so NetSuite can ask them to approve us."""
    pair = _resolve(credentials)
    query = urlencode(
        {
            "response_type": "code",
            "client_id": pair.client_id,
            "redirect_uri": settings.netsuite_redirect_uri,
            "scope": SCOPE,
            "state": state,
        }
    )
    return f"{authorize_endpoint(account_id)}?{query}"


def _token_request(
    account_id: str,
    data: dict[str, str],
    client: httpx.Client | None = None,
    credentials: Credentials | None = None,
) -> TokenSet:
    pair = _resolve(credentials)
    owned = client is None
    client = client or httpx.Client(timeout=REQUEST_TIMEOUT)
    try:
        response = client.post(
            token_endpoint(account_id),
            data=data,
            auth=(pair.client_id, pair.client_secret),
            headers={"Accept": "application/json"},
        )
    finally:
        if owned:
            client.close()

    if response.status_code != 200:
        raise ConnectorError(
            f"NetSuite refused the token request ({response.status_code}). "
            "Check the account ID, the integration record's client id and secret, "
            "and that the redirect URI on the integration record matches exactly."
        )

    body = response.json()
    if "access_token" not in body or "refresh_token" not in body:
        raise ConnectorError("NetSuite did not return a usable token.")

    return TokenSet(
        access_token=body["access_token"],
        refresh_token=body["refresh_token"],
        expires_at=datetime.now(timezone.utc)
        + timedelta(seconds=int(body.get("expires_in", 3600))),
    )


def exchange_code(
    code: str,
    client: httpx.Client | None = None,
    account_id: str = "",
    credentials: Credentials | None = None,
) -> TokenSet:
    """Turn the one-time code from the redirect into tokens."""
    return _token_request(
        account_id,
        {
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": settings.netsuite_redirect_uri,
        },
        client,
        credentials,
    )


def refresh_tokens(
    refresh_token: str,
    client: httpx.Client | None = None,
    account_id: str = "",
    credentials: Credentials | None = None,
) -> TokenSet:
    """Swap a refresh token for a new pair.

    NetSuite's refresh token lasts far longer than the access token but does
    expire, and a connection that sits unused past that has to be re-authorised.
    """
    return _token_request(
        account_id,
        {"grant_type": "refresh_token", "refresh_token": refresh_token},
        client,
        credentials,
    )


# ---------- reading purchase orders ----------

# One row per purchase order line. The order total comes from the transaction,
# the item details from the line. mainline/taxline rows are summary rows that
# carry no item, so they are left out.
PURCHASE_ORDER_QUERY = """
SELECT
  t.tranid                       AS po_number,
  t.trandate                     AS created_date,
  t.status                       AS status,
  ABS(t.foreigntotal)            AS total_amount,
  BUILTIN.DF(t.entity)           AS vendor,
  ABS(tl.quantity)               AS quantity,
  ABS(tl.rate)                   AS unit_price,
  BUILTIN.DF(tl.item)            AS item,
  tl.linesequencenumber          AS line_number
FROM transaction t
JOIN transactionline tl ON tl.transaction = t.id
WHERE t.type = 'PurchOrd'
  AND tl.mainline = 'F'
  AND tl.taxline = 'F'
ORDER BY t.id, tl.linesequencenumber
"""


def _money(value) -> Decimal:
    try:
        return Decimal(str(value if value is not None else 0)).quantize(Decimal("0.01"))
    except (InvalidOperation, ValueError):
        return Decimal("0.00")


def _as_date(value) -> date:
    text = str(value or "")[:10]
    for pattern in ("%Y-%m-%d", "%d/%m/%Y", "%m/%d/%Y"):
        try:
            return datetime.strptime(text, pattern).date()
        except ValueError:
            continue
    return datetime.now(timezone.utc).date()


def rows_to_purchase_orders(rows: list[dict]) -> list[PurchaseOrder]:
    """Fold the line rows into one purchase order each.

    Our PurchaseOrder carries a single item, so the first line of each order
    supplies the description, quantity and unit price while the total stays the
    order's own. Rows arrive ordered by line number, so "first" is the first line.
    """
    orders: dict[str, PurchaseOrder] = {}

    for row in rows:
        number = str(row.get("po_number") or "").strip()
        if not number:
            continue  # no number means nothing to match an invoice against

        try:
            quantity = max(int(float(row.get("quantity") or 1)), 1)
        except (TypeError, ValueError):
            quantity = 1

        unit_price = _money(row.get("unit_price"))
        line = PurchaseOrderLine(
            description=str(row.get("item") or "Purchase order line")[:300],
            quantity=quantity,
            unit_price=unit_price,
            amount=(unit_price * quantity).quantize(Decimal("0.01")),
        )

        if number in orders:
            # Another line of an order already seen
            orders[number].lines.append(line)
            continue

        orders[number] = PurchaseOrder(
            po_number=number,
            vendor=str(row.get("vendor") or "Unknown vendor")[:200],
            item=line.description,
            quantity=quantity,
            unit_price=unit_price,
            total_amount=_money(row.get("total_amount")),
            status=str(row.get("status") or "Open")[:30],
            created_date=_as_date(row.get("created_date")),
            lines=[line],
        )

    return list(orders.values())


def fetch_purchase_orders(
    access_token: str,
    account_id: str,
    client: httpx.Client | None = None,
    page_size: int = PAGE_SIZE,
) -> list[PurchaseOrder]:
    """Every purchase order in the connected account, a page at a time."""
    owned = client is None
    client = client or httpx.Client(timeout=REQUEST_TIMEOUT)

    rows: list[dict] = []
    offset = 0

    try:
        while True:
            response = client.post(
                suiteql_endpoint(account_id),
                params={"limit": page_size, "offset": offset},
                json={"q": PURCHASE_ORDER_QUERY},
                headers={
                    "Authorization": f"Bearer {access_token}",
                    "Content-Type": "application/json",
                    "Accept": "application/json",
                    # SuiteQL requires this header; without it NetSuite refuses
                    "Prefer": "transient",
                },
            )

            if response.status_code == 401:
                raise ConnectorError("NetSuite rejected the token. Reconnect the account.")
            if response.status_code == 403:
                raise ConnectorError(
                    "NetSuite refused the query. The integration's role needs permission "
                    "to read purchase orders and to use SuiteQL."
                )
            if response.status_code != 200:
                raise ConnectorError(
                    f"NetSuite returned {response.status_code} when reading purchase orders."
                )

            body = response.json()
            batch = body.get("items") or []
            rows.extend(batch)

            if not body.get("hasMore") or not batch:
                return rows_to_purchase_orders(rows)
            offset += len(batch)
    finally:
        if owned:
            client.close()
