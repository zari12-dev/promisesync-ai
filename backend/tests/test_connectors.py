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

from app.connectors import quickbooks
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

    assert set(body) == {"quickbooks", "google_meet", "zoom"}

    # Two kinds of provider: one brings orders in, the other brings promises in
    assert body["quickbooks"]["capability"] == "purchase_orders"
    # Zoom is listed as a transcript provider even though a free plan never
    # yields one: what the connection is really for is booking the meeting, so
    # that the recording's folder carries the order number. A sync that finds
    # nothing is a plan matter, not a fault.
    for provider in ("google_meet", "zoom"):
        assert body[provider]["capability"] == "transcripts"

    for entry in body.values():
        assert entry["status"] == "disconnected"

    # No credentials in .env during tests, and the UI is told so plainly
    for provider in ("quickbooks", "google_meet", "zoom"):
        assert body[provider]["configured"] is False

    # None of the three asks for an account of its own: each one redirects the
    # person to the provider, who already knows which account they are in.
    for provider in ("quickbooks", "google_meet", "zoom"):
        assert body[provider]["needs_account_id"] is False
        assert body[provider]["auth_style"] == "redirect"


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


# ---------- a button that cannot work is worse than no button ----------

def test_zoom_offers_no_sync_because_it_could_never_succeed(client):
    body = {c["provider"]: c for c in client.get("/api/connectors").json()}

    assert body["zoom"]["can_sync"] is False
    # The two that really do fetch something keep theirs
    assert body["quickbooks"]["can_sync"] is True
    assert body["google_meet"]["can_sync"] is True


def test_asking_zoom_to_sync_is_refused_before_it_can_do_harm(client):
    """Hiding the button is not the protection; this is.

    A plain POST to this path is what marked a working Zoom connection
    broken and left the manager unable to book a meeting — the one thing a
    free plan can do. A stale page or a retry would do it again.
    """
    answer = client.post("/api/connectors/zoom/sync")

    assert answer.status_code == 409
    body = answer.json()
    assert body["code"] == "NOTHING_TO_SYNC"
    assert "stay on the computer that made them" in body["detail"]


def test_an_old_sync_error_is_not_shown_for_a_connector_that_cannot_sync(
    client, session, configured
):
    """Taking the button away must not leave an error nobody can clear.

    The free-plan Zoom connection carries a sync error from before it was
    known that syncing could never work. With no Sync button left, nothing
    can ever replace it, so a perfectly healthy connection would read as
    broken for good — on the very page somebody checks when they think
    something is wrong.
    """
    from app.models.connection import ConnectionRecord

    org_id = client.get("/api/auth/me").json()["organisation_id"]
    session.add(
        ConnectionRecord(
            org_id=org_id,
            provider="zoom",
            status="connected",
            # Both halves of a stale sync result, not just the error: a date
            # saying "last synced Tuesday" is its own quiet lie about a
            # connection that cannot sync at all.
            last_sync_at=datetime(2026, 12, 11, 9, 52, tzinfo=timezone.utc),
            last_sync_error="Zoom will not list cloud recordings: missing scope.",
        )
    )
    session.commit()

    zoom = next(c for c in client.get("/api/connectors").json() if c["provider"] == "zoom")

    assert zoom["status"] == "connected"
    assert zoom["can_sync"] is False
    assert zoom["last_sync_error"] is None
    assert zoom["last_sync_at"] is None
