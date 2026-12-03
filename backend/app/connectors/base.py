"""What every ERP connector shares.

Each provider module exposes the same handful of names, so the service layer in
app/services/connectors.py never needs to know which system it is talking to:

    PROVIDER, DISPLAY_NAME, EXPIRY_MARGIN
    NEEDS_ACCOUNT_ID, ACCOUNT_ID_LABEL, ACCOUNT_ID_HELP
    authorize_url(state, account_id) -> str
    exchange_code(code, client, account_id) -> TokenSet
    refresh_tokens(refresh_token, client, account_id) -> TokenSet
    fetch_purchase_orders(access_token, account_id, client) -> list[PurchaseOrder]
"""

from dataclasses import dataclass
from datetime import datetime, timedelta

# Refresh a little early, so a long sync cannot start on a token about to expire
EXPIRY_MARGIN = timedelta(minutes=5)

REQUEST_TIMEOUT = 30.0


class ConnectorError(RuntimeError):
    """Something the provider said no to, phrased for a person."""


@dataclass
class TokenSet:
    access_token: str
    refresh_token: str
    expires_at: datetime
