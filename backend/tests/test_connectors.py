"""ERP connectors, driven against a fake Intuit.

No real credentials are involved: every HTTP call goes through an httpx
MockTransport returning the shapes Intuit documents, so the OAuth handshake,
token refresh, mapping and sync are all exercised end to end.
"""

import json
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import httpx
import pytest
from cryptography.fernet import Fernet
from sqlalchemy import select

from app.connectors import netsuite, quickbooks
from app.connectors.base import ConnectorError
from app.core import crypto
from app.core.config import settings
from app.models.connection import ConnectionRecord, OAuthStateRecord
from app.models.purchase_order import PurchaseOrderRecord
from app.models.user import UserRecord
from app.services import connectors
from app.services.auth import create_organisation, create_user

# One purchase order as the Accounting API returns it
QBO_PURCHASE_ORDER = {
    "DocNumber": "PO-5001",
    "TxnDate": "2026-11-03",
    "TotalAmt": 2400.00,
    "POStatus": "Open",
    "VendorRef": {"value": "56", "name": "Northwind Components"},
    "Line": [
        {
            "Amount": 2400.00,
            "DetailType": "ItemBasedExpenseLineDetail",
            "Description": "Bearing assembly",
            "ItemBasedExpenseLineDetail": {
                "ItemRef": {"value": "9", "name": "Bearing assembly"},
                "Qty": 120,
                "UnitPrice": 20.00,
            },
        }
    ],
}


@pytest.fixture
def configured(monkeypatch):
    """An app registered with Intuit, and a key to encrypt tokens with."""
    monkeypatch.setattr(settings, "quickbooks_client_id", "test-client-id")
    monkeypatch.setattr(settings, "quickbooks_client_secret", "test-client-secret")
    monkeypatch.setattr(settings, "quickbooks_environment", "sandbox")
    monkeypatch.setattr(settings, "encryption_key", Fernet.generate_key().decode())
    crypto.reset_cache()
    yield
    crypto.reset_cache()


def fake_intuit(
    *,
    purchase_orders: list[dict] | None = None,
    token_status: int = 200,
    query_status: int = 200,
    access_token: str = "access-1",
    refresh_token: str = "refresh-1",
    seen: list[httpx.Request] | None = None,
) -> httpx.Client:
    """An httpx client that answers like Intuit, without leaving the machine."""
    orders = QBO_PURCHASE_ORDER if purchase_orders is None else purchase_orders
    batch = orders if isinstance(orders, list) else [orders]

    def handler(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(request)

        if request.url.path.endswith("/tokens/bearer"):
            if token_status != 200:
                return httpx.Response(token_status, json={"error": "invalid_grant"})
            return httpx.Response(
                200,
                json={
                    "access_token": access_token,
                    "refresh_token": refresh_token,
                    "expires_in": 3600,
                    "token_type": "bearer",
                },
            )

        if request.url.path.endswith("/query"):
            if query_status != 200:
                return httpx.Response(query_status, json={"Fault": {}})
            start = int(request.url.params.get("query", "").split("STARTPOSITION ")[1].split()[0])
            page = batch if start == 1 else []
            return httpx.Response(200, json={"QueryResponse": {"PurchaseOrder": page}})

        return httpx.Response(404)

    return httpx.Client(transport=httpx.MockTransport(handler))


@pytest.fixture
def org_user(session):
    org = create_organisation(session, "Connector Test Org")
    user = create_user(session, org.id, "erp@example.com", "ERP Tester", "a-good-password")
    session.commit()
    return org, user


# ---------- mapping what QuickBooks returns ----------

def test_a_quickbooks_purchase_order_becomes_our_own_schema():
    order = quickbooks.to_purchase_order(QBO_PURCHASE_ORDER)

    assert order.po_number == "PO-5001"
    assert order.vendor == "Northwind Components"
    assert order.item == "Bearing assembly"
    assert order.quantity == 120
    assert order.unit_price == Decimal("20.00")
    assert order.total_amount == Decimal("2400.00")
    assert order.status == "Open"
    assert str(order.created_date) == "2026-11-03"


def test_an_order_with_no_number_is_skipped():
    """It could never be matched to an invoice, so inventing one would be worse."""
    assert quickbooks.to_purchase_order({**QBO_PURCHASE_ORDER, "DocNumber": ""}) is None


def test_subtotal_lines_are_stepped_over():
    raw = {
        **QBO_PURCHASE_ORDER,
        "Line": [
            {"Amount": 2400.00, "DetailType": "SubTotalLineDetail", "SubTotalLineDetail": {}},
            QBO_PURCHASE_ORDER["Line"][0],
        ],
    }

    order = quickbooks.to_purchase_order(raw)
    assert order.quantity == 120
    assert order.unit_price == Decimal("20.00")


def test_a_missing_quantity_does_not_break_the_schema():
    """Our schema requires a positive quantity; QuickBooks does not always send one."""
    raw = {
        **QBO_PURCHASE_ORDER,
        "Line": [
            {
                "Amount": 500.0,
                "DetailType": "AccountBasedExpenseLineDetail",
                "Description": "Consulting",
                "AccountBasedExpenseLineDetail": {},
            }
        ],
    }

    order = quickbooks.to_purchase_order(raw)
    assert order.quantity == 1
    assert order.item == "Consulting"


# ---------- the authorisation handshake ----------

def test_authorize_url_carries_the_state_and_asks_only_to_read(session, org_user, configured):
    org, user = org_user

    url = connectors.start_authorisation(session, org.id, user.id, "quickbooks")

    state = session.scalar(select(OAuthStateRecord))
    assert state.org_id == org.id
    assert f"state={state.state}" in url
    assert "com.intuit.quickbooks.accounting" in url
    assert "response_type=code" in url


def test_authorize_is_refused_when_no_intuit_app_is_set_up(session, org_user):
    org, user = org_user

    with pytest.raises(ConnectorError, match="not set up"):
        connectors.start_authorisation(session, org.id, user.id, "quickbooks")


def test_the_callback_stores_an_encrypted_token(session, org_user, configured):
    org, user = org_user
    url = connectors.start_authorisation(session, org.id, user.id, "quickbooks")
    state = url.split("state=")[1]

    connection = connectors.complete_authorisation(
        session,
        state=state,
        provider="quickbooks",
        code="the-code",
        external_id="4620816365",
        client=fake_intuit(),
    )
    session.commit()

    assert connection.status == "connected"
    assert connection.external_id == "4620816365"
    # Stored encrypted, not as it arrived
    assert connection.refresh_token != "refresh-1"
    assert crypto.decrypt(connection.refresh_token) == "refresh-1"


def test_a_state_cannot_be_used_twice(session, org_user, configured):
    """Otherwise a leaked redirect could be replayed."""
    org, user = org_user
    state = connectors.start_authorisation(session, org.id, user.id, "quickbooks").split("state=")[1]

    connectors.complete_authorisation(
        session, state=state, provider="quickbooks", code="c", external_id="1", client=fake_intuit()
    )

    with pytest.raises(ConnectorError, match="already been used"):
        connectors.complete_authorisation(
            session, state=state, provider="quickbooks", code="c", external_id="1",
            client=fake_intuit(),
        )


def test_an_unknown_state_is_refused(session, configured):
    with pytest.raises(ConnectorError, match="not one we started"):
        connectors.complete_authorisation(
            session, state="made-up", provider="quickbooks", code="c", external_id="1",
            client=fake_intuit(),
        )


def test_an_expired_state_is_refused(session, org_user, configured):
    org, user = org_user
    state = connectors.start_authorisation(session, org.id, user.id, "quickbooks").split("state=")[1]

    record = session.scalar(select(OAuthStateRecord))
    record.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
    session.flush()

    with pytest.raises(ConnectorError, match="expired"):
        connectors.complete_authorisation(
            session, state=state, provider="quickbooks", code="c", external_id="1",
            client=fake_intuit(),
        )


def test_intuit_refusing_the_code_is_reported_plainly(session, org_user, configured):
    org, user = org_user
    state = connectors.start_authorisation(session, org.id, user.id, "quickbooks").split("state=")[1]

    with pytest.raises(ConnectorError, match="refused the token request"):
        connectors.complete_authorisation(
            session, state=state, provider="quickbooks", code="bad", external_id="1",
            client=fake_intuit(token_status=400),
        )


# ---------- tokens staying usable ----------

def connect(session, org, user, client=None):
    state = connectors.start_authorisation(session, org.id, user.id, "quickbooks").split("state=")[1]
    connection = connectors.complete_authorisation(
        session, state=state, provider="quickbooks", code="c", external_id="realm-1",
        client=client or fake_intuit(),
    )
    session.commit()
    return connection


def test_a_live_token_is_reused_without_calling_intuit(session, org_user, configured):
    org, user = org_user
    connection = connect(session, org, user)

    seen: list[httpx.Request] = []
    token = connectors.usable_access_token(session, connection, fake_intuit(seen=seen))

    assert token == "access-1"
    assert seen == []  # nothing was asked of Intuit


def test_an_expired_token_is_refreshed_and_the_new_refresh_token_kept(
    session, org_user, configured
):
    """Intuit rotates the refresh token. Keeping the old one kills the connection."""
    org, user = org_user
    connection = connect(session, org, user)
    connection.access_expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
    session.flush()

    token = connectors.usable_access_token(
        session,
        connection,
        fake_intuit(access_token="access-2", refresh_token="refresh-2"),
    )

    assert token == "access-2"
    assert crypto.decrypt(connection.refresh_token) == "refresh-2"


def test_a_token_encrypted_with_a_different_key_fails_loudly(
    session, org_user, configured, monkeypatch
):
    org, user = org_user
    connection = connect(session, org, user)

    monkeypatch.setattr(settings, "encryption_key", Fernet.generate_key().decode())
    crypto.reset_cache()

    with pytest.raises(ConnectorError, match="ENCRYPTION_KEY"):
        connectors.usable_access_token(session, connection, fake_intuit())
    assert connection.status == "error"


# ---------- syncing ----------

def test_sync_saves_purchase_orders_for_the_right_organisation(session, org_user, configured):
    org, user = org_user
    connection = connect(session, org, user)

    result = connectors.sync_purchase_orders(session, connection, fake_intuit())

    assert result["saved"] == ["PO-5001"]
    saved = session.scalar(select(PurchaseOrderRecord))
    assert saved.po_number == "PO-5001"
    assert saved.org_id == org.id
    assert saved.total_amount == Decimal("2400.00")

    assert connection.last_sync_at is not None
    assert connection.last_sync_error is None
    assert connection.purchase_orders_synced == 1


def test_syncing_twice_updates_rather_than_duplicates(session, org_user, configured):
    org, user = org_user
    connection = connect(session, org, user)

    connectors.sync_purchase_orders(session, connection, fake_intuit())
    second = connectors.sync_purchase_orders(session, connection, fake_intuit())

    assert second["saved"] == []
    assert second["updated"] == ["PO-5001"]
    assert len(list(session.scalars(select(PurchaseOrderRecord)))) == 1


def test_a_failed_sync_is_recorded_on_the_connection(session, org_user, configured):
    org, user = org_user
    connection = connect(session, org, user)

    with pytest.raises(ConnectorError):
        connectors.sync_purchase_orders(session, connection, fake_intuit(query_status=500))

    assert connection.status == "error"
    assert "500" in connection.last_sync_error


def test_an_expired_session_at_intuit_asks_for_a_reconnect(session, org_user, configured):
    org, user = org_user
    connection = connect(session, org, user)

    with pytest.raises(ConnectorError, match="Reconnect"):
        connectors.sync_purchase_orders(session, connection, fake_intuit(query_status=401))


def test_disconnecting_forgets_the_tokens_but_keeps_the_orders(session, org_user, configured):
    org, user = org_user
    connection = connect(session, org, user)
    connectors.sync_purchase_orders(session, connection, fake_intuit())

    connectors.disconnect(session, connection)
    session.commit()

    assert connection.status == "disconnected"
    assert connection.access_token is None
    assert connection.refresh_token is None
    # The purchase orders already pulled in are still there
    assert len(list(session.scalars(select(PurchaseOrderRecord)))) == 1


# ---------- the HTTP surface ----------

def test_the_connections_list_needs_a_session(anon_client):
    assert anon_client.get("/api/connectors").status_code == 401


def test_the_connections_list_shows_what_this_build_supports(client):
    body = {c["provider"]: c for c in client.get("/api/connectors").json()}

    assert set(body) == {"quickbooks", "netsuite", "zoom", "google_meet", "teams"}

    # Two kinds of provider: one brings orders in, the other brings promises in
    assert body["quickbooks"]["capability"] == "purchase_orders"
    assert body["netsuite"]["capability"] == "purchase_orders"
    for provider in ("zoom", "google_meet", "teams"):
        assert body[provider]["capability"] == "transcripts"

    for entry in body.values():
        assert entry["status"] == "disconnected"

    # No credentials in .env during tests, and the UI is told so plainly...
    for provider in ("quickbooks", "zoom", "google_meet", "teams"):
        assert body[provider]["configured"] is False

    # ...except NetSuite, where the customer brings their own integration, so
    # the server never has anything to configure
    assert body["netsuite"]["configured"] is True
    assert body["netsuite"]["needs_own_credentials"] is True

    # QuickBooks has one authorisation URL; NetSuite's and Teams' need an account
    assert body["quickbooks"]["needs_account_id"] is False
    assert body["zoom"]["needs_account_id"] is False
    assert body["netsuite"]["needs_account_id"] is True
    assert body["teams"]["needs_account_id"] is True
    assert "account ID" in body["netsuite"]["account_id_label"]

    # Teams cannot redirect anyone: a transcript needs an application permission
    assert body["teams"]["auth_style"] == "client_credentials"
    assert body["zoom"]["auth_style"] == "redirect"


def test_authorize_explains_itself_when_no_app_is_configured(client):
    response = client.post("/api/connectors/quickbooks/authorize")

    assert response.status_code == 400
    assert response.json()["code"] == "CONNECTOR_UNAVAILABLE"
    assert "backend/.env" in response.json()["detail"]


def test_syncing_an_unconnected_system_is_refused(client):
    response = client.post("/api/connectors/quickbooks/sync")

    assert response.status_code == 409
    assert response.json()["code"] == "NOT_CONNECTED"


def test_one_organisation_cannot_see_anothers_connection(client, other_client, session, configured):
    """A connection is a key to someone's accounting system."""
    user = session.scalar(select(UserRecord).where(UserRecord.email == "reviewer@example.com"))
    session.add(
        ConnectionRecord(
            org_id=user.org_id, provider="quickbooks", status="connected", external_id="realm-1"
        )
    )
    session.commit()

    mine = next(c for c in client.get("/api/connectors").json() if c["provider"] == "quickbooks")
    theirs = next(
        c for c in other_client.get("/api/connectors").json() if c["provider"] == "quickbooks"
    )

    assert mine["status"] == "connected"
    assert theirs["status"] == "disconnected"
    assert theirs["company_id"] is None


# ---------- NetSuite ----------

NETSUITE_ROWS = [
    {
        "po_number": "PO-7781",
        "created_date": "2026-11-14",
        "status": "Pending Receipt",
        "total_amount": "3150.00",
        "vendor": "Harbour Steel",
        "quantity": "105",
        "unit_price": "30.00",
        "item": "Steel plate 4mm",
        "line_number": "1",
    },
    {   # a second line of the same order: the first line is the one kept
        "po_number": "PO-7781",
        "created_date": "2026-11-14",
        "status": "Pending Receipt",
        "total_amount": "3150.00",
        "vendor": "Harbour Steel",
        "quantity": "2",
        "unit_price": "75.00",
        "item": "Delivery",
        "line_number": "2",
    },
]


@pytest.fixture
def netsuite_configured(monkeypatch):
    monkeypatch.setattr(settings, "netsuite_client_id", "ns-client")
    monkeypatch.setattr(settings, "netsuite_client_secret", "ns-secret")
    monkeypatch.setattr(settings, "encryption_key", Fernet.generate_key().decode())
    crypto.reset_cache()
    yield
    crypto.reset_cache()


def fake_netsuite(
    *, rows: list[dict] | None = None, status: int = 200, seen: list[httpx.Request] | None = None
) -> httpx.Client:
    batch = NETSUITE_ROWS if rows is None else rows

    def handler(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(request)
        if request.url.path.endswith("/oauth2/v1/token"):
            return httpx.Response(
                200,
                json={
                    "access_token": "ns-access",
                    "refresh_token": "ns-refresh",
                    "expires_in": 3600,
                },
            )
        if request.url.path.endswith("/suiteql"):
            if status != 200:
                return httpx.Response(status, json={})
            return httpx.Response(200, json={"items": batch, "hasMore": False, "count": len(batch)})
        return httpx.Response(404)

    return httpx.Client(transport=httpx.MockTransport(handler))


@pytest.mark.parametrize(
    "given, expected",
    [("1234567", "1234567"), ("1234567_SB1", "1234567-sb1"), (" 1234567_sb2 ", "1234567-sb2")],
)
def test_the_account_id_is_turned_into_a_host_name(given, expected):
    """NetSuite writes it with an underscore; the host name needs a hyphen."""
    assert netsuite.host_account(given) == expected


@pytest.mark.parametrize("bad", ["", "   ", "not a real one!"])
def test_a_bad_account_id_is_refused(bad):
    with pytest.raises(ConnectorError):
        netsuite.host_account(bad)


def test_netsuite_urls_are_account_specific():
    assert "1234567-sb1.app.netsuite.com" in netsuite.authorize_endpoint("1234567_SB1")
    assert "1234567-sb1.suitetalk.api.netsuite.com" in netsuite.suiteql_endpoint("1234567_SB1")


def test_netsuite_cannot_be_authorised_without_an_account_id(
    session, org_user, netsuite_configured
):
    org, user = org_user

    with pytest.raises(ConnectorError, match="account ID is required"):
        connectors.start_authorisation(session, org.id, user.id, "netsuite")


def test_the_netsuite_authorize_url_points_at_that_account(
    session, org_user, netsuite_configured
):
    org, user = org_user

    url = connectors.start_authorisation(session, org.id, user.id, "netsuite", "1234567_SB1")

    assert url.startswith("https://1234567-sb1.app.netsuite.com/")
    assert "scope=rest_webservices" in url
    state = session.scalar(select(OAuthStateRecord))
    assert state.account_id == "1234567_SB1"


def test_netsuite_lines_fold_into_one_purchase_order_each():
    orders = netsuite.rows_to_purchase_orders(NETSUITE_ROWS)

    assert len(orders) == 1
    order = orders[0]
    assert order.po_number == "PO-7781"
    assert order.vendor == "Harbour Steel"
    assert order.item == "Steel plate 4mm"   # the first line
    assert order.quantity == 105
    assert order.unit_price == Decimal("30.00")
    assert order.total_amount == Decimal("3150.00")  # the order's own total


def test_a_netsuite_row_with_no_number_is_skipped():
    assert netsuite.rows_to_purchase_orders([{**NETSUITE_ROWS[0], "po_number": ""}]) == []


def test_a_full_netsuite_connect_and_sync(session, org_user, netsuite_configured):
    org, user = org_user
    url = connectors.start_authorisation(session, org.id, user.id, "netsuite", "1234567_SB1")
    state = url.split("state=")[1].split("&")[0]

    connection = connectors.complete_authorisation(
        session,
        state=state,
        provider="netsuite",
        code="ns-code",
        external_id="",
        client=fake_netsuite(),
    )
    session.commit()

    # With no id in the redirect, the account from the handshake is what is kept
    assert connection.external_id == "1234567_SB1"
    assert crypto.decrypt(connection.refresh_token) == "ns-refresh"

    result = connectors.sync_purchase_orders(session, connection, fake_netsuite())

    assert result["saved"] == ["PO-7781"]
    saved = session.scalar(
        select(PurchaseOrderRecord).where(PurchaseOrderRecord.po_number == "PO-7781")
    )
    assert saved.org_id == org.id
    assert saved.total_amount == Decimal("3150.00")


def test_suiteql_is_asked_for_with_the_header_netsuite_requires(
    session, org_user, netsuite_configured
):
    """Without Prefer: transient NetSuite refuses the query outright."""
    org, user = org_user
    url = connectors.start_authorisation(session, org.id, user.id, "netsuite", "1234567")
    state = url.split("state=")[1].split("&")[0]
    connection = connectors.complete_authorisation(
        session, state=state, provider="netsuite", code="c", external_id="",
        client=fake_netsuite(),
    )

    seen: list[httpx.Request] = []
    connectors.sync_purchase_orders(session, connection, fake_netsuite(seen=seen))

    query = next(r for r in seen if r.url.path.endswith("/suiteql"))
    assert query.headers["Prefer"] == "transient"
    assert query.headers["Authorization"] == "Bearer ns-access"


def test_a_role_without_permission_says_so(session, org_user, netsuite_configured):
    org, user = org_user
    url = connectors.start_authorisation(session, org.id, user.id, "netsuite", "1234567")
    state = url.split("state=")[1].split("&")[0]
    connection = connectors.complete_authorisation(
        session, state=state, provider="netsuite", code="c", external_id="",
        client=fake_netsuite(),
    )

    with pytest.raises(ConnectorError, match="permission"):
        connectors.sync_purchase_orders(session, connection, fake_netsuite(status=403))


def test_netsuite_authorize_over_http_needs_an_account_id(client):
    """The API refuses rather than building a nonsense URL."""
    response = client.post("/api/connectors/netsuite/authorize", json={"account_id": ""})

    assert response.status_code == 400
    assert response.json()["code"] == "CONNECTOR_UNAVAILABLE"


# ---------- a customer's own NetSuite integration ----------

CUSTOMER = {"client_id": "their-integration-id", "client_secret": "their-integration-secret"}


def test_netsuite_asks_the_customer_for_their_own_credentials(client):
    """Unlike the others, a NetSuite integration lives in the customer's account."""
    entry = next(c for c in client.get("/api/connectors").json() if c["provider"] == "netsuite")

    assert entry["needs_own_credentials"] is True
    assert entry["has_credentials"] is False
    assert "Manage Integrations" in entry["credentials_help"]
    # Never a server-side blocker: the customer brings the pair
    assert entry["configured"] is True

    others = {
        c["provider"]: c
        for c in client.get("/api/connectors").json()
        if c["provider"] != "netsuite"
    }
    assert all(c["needs_own_credentials"] is False for c in others.values())


def test_the_secret_is_never_returned_by_the_api(client, session, configured):
    client.post(
        "/api/connectors/netsuite/authorize",
        json={"account_id": "1234567_SB1", **CUSTOMER},
    )

    entry = next(c for c in client.get("/api/connectors").json() if c["provider"] == "netsuite")

    assert entry["has_credentials"] is True
    assert "client_secret" not in entry
    assert CUSTOMER["client_secret"] not in json.dumps(entry)


def test_the_customers_pair_is_stored_encrypted(session, org_user, configured):
    org, user = org_user

    connectors.start_authorisation(
        session, org.id, user.id, "netsuite", "1234567_SB1", **CUSTOMER
    )
    session.commit()

    record = session.scalar(
        select(ConnectionRecord).where(ConnectionRecord.provider == "netsuite")
    )
    assert record.client_secret != CUSTOMER["client_secret"]
    pair = connectors.credentials_of(record)
    assert pair.client_id == CUSTOMER["client_id"]
    assert pair.client_secret == CUSTOMER["client_secret"]


def test_the_authorize_url_uses_the_customers_client_id(session, org_user, configured):
    org, user = org_user

    url = connectors.start_authorisation(
        session, org.id, user.id, "netsuite", "1234567_SB1", **CUSTOMER
    )

    assert f"client_id={CUSTOMER['client_id']}" in url
    assert url.startswith("https://1234567-sb1.app.netsuite.com/")


def test_two_customers_use_their_own_integrations(session, new_session, configured):
    """The whole point: one company's NetSuite keys never serve another's."""
    from app.services.auth import create_organisation, create_user

    first = create_organisation(session, "First Co")
    second = create_organisation(session, "Second Co")
    u1 = create_user(session, first.id, "a@first.example", "A", "a-good-password")
    u2 = create_user(session, second.id, "b@second.example", "B", "a-good-password")
    session.commit()

    url1 = connectors.start_authorisation(
        session, first.id, u1.id, "netsuite", "111_SB1", "first-id", "first-secret"
    )
    url2 = connectors.start_authorisation(
        session, second.id, u2.id, "netsuite", "222_SB1", "second-id", "second-secret"
    )
    session.commit()

    assert "client_id=first-id" in url1 and "111-sb1" in url1
    assert "client_id=second-id" in url2 and "222-sb1" in url2

    pairs = {
        c.org_id: connectors.credentials_of(c).client_secret
        for c in session.scalars(
            select(ConnectionRecord).where(ConnectionRecord.provider == "netsuite")
        )
    }
    assert pairs == {first.id: "first-secret", second.id: "second-secret"}


def test_netsuite_without_any_credentials_says_what_is_needed(session, org_user):
    org, user = org_user

    with pytest.raises(ConnectorError, match="integration record created inside your own"):
        connectors.start_authorisation(session, org.id, user.id, "netsuite", "1234567")


def test_disconnecting_forgets_the_customers_credentials(session, org_user, configured):
    org, user = org_user
    connectors.start_authorisation(
        session, org.id, user.id, "netsuite", "1234567_SB1", **CUSTOMER
    )
    session.commit()

    record = session.scalar(
        select(ConnectionRecord).where(ConnectionRecord.provider == "netsuite")
    )
    connectors.disconnect(session, record)
    session.commit()

    assert record.client_id is None
    assert record.client_secret is None
