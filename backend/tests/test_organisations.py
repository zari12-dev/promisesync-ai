"""Organisations: one customer's books must never reach another's screen.

These are the tests that matter most in the whole suite. A leak here is not a
wrong number on a page — it is one company reading another company's invoices.
"""

import pytest
from sqlalchemy import select

from app.models.invoice import InvoiceRecord
from app.models.organisation import OrganisationRecord
from app.models.user import UserRecord
from tests.conftest import (
    ALL_FILES,
    OTHER_USER,
    TEST_ORG_NAME,
    TEST_USER,
    upload_payload,
)

GOOD_NOTE = "Checked this with the supplier before deciding."


# ---------- a new organisation starts empty ----------

def test_a_brand_new_account_sees_nothing(client):
    """The first thing a new customer sees is an empty ledger, not someone else's."""
    assert client.get("/api/invoices").json() == []
    assert client.get("/api/purchase-orders").json() == []
    assert client.get("/api/deals").json() == []

    stats = client.get("/api/stats").json()
    assert stats["total_invoices"] == 0
    assert stats["purchase_orders"] == 0
    assert stats["total_billed"] == "0.00"


def test_a_second_organisation_still_sees_nothing_after_the_first_uploads(
    loaded_client, other_client
):
    assert len(loaded_client.get("/api/invoices").json()) == 3
    assert other_client.get("/api/invoices").json() == []
    assert other_client.get("/api/stats").json()["total_invoices"] == 0


# ---------- the isolation boundary ----------

def test_one_organisation_cannot_open_anothers_invoice(loaded_client, other_client):
    assert loaded_client.get("/api/invoices/INV-2281").status_code == 200

    response = other_client.get("/api/invoices/INV-2281")

    assert response.status_code == 404
    assert response.json()["code"] == "INVOICE_NOT_FOUND"


def test_one_organisation_cannot_decide_on_anothers_invoice(loaded_client, other_client):
    response = other_client.post(
        "/api/invoices/INV-2281/decision",
        json={"action": "approve_short_pay", "call_note": GOOD_NOTE},
    )

    assert response.status_code == 404
    # And the real owner's invoice is untouched
    assert loaded_client.get("/api/invoices/INV-2281").json()["status"] == "overbilled"


def test_audit_trails_do_not_mix(loaded_client, other_client):
    assert len(loaded_client.get("/api/audit").json()) > 0
    assert other_client.get("/api/audit").json() == []


def test_deals_do_not_leak_through_the_po_filter(loaded_client, other_client):
    """PO-104 exists for the first organisation; asking for it must not reveal it."""
    assert len(loaded_client.get("/api/deals", params={"po_number": "PO-104"}).json()) == 2
    assert other_client.get("/api/deals", params={"po_number": "PO-104"}).json() == []


def test_search_cannot_reach_across_organisations(loaded_client, other_client):
    assert len(loaded_client.get("/api/invoices", params={"q": "acme"}).json()) == 1
    assert other_client.get("/api/invoices", params={"q": "acme"}).json() == []


# ---------- the same documents in two organisations ----------

def test_both_organisations_can_upload_the_same_files(loaded_client, other_client):
    """The old schema made PO numbers and file hashes globally unique.

    Two customers both having a PO-104, or the same supplier invoicing both of
    them, must not collide.
    """
    response = other_client.post("/api/uploads", files=upload_payload(ALL_FILES))

    assert response.status_code == 200
    assert [report["ok"] for report in response.json()["reports"]] == [True] * 6

    # Both now hold their own copy, with their own verdicts
    for browser in (loaded_client, other_client):
        invoices = browser.get("/api/invoices").json()
        assert [i["invoice_number"] for i in invoices] == ["INV-2281", "INV-2294", "INV-2285"]
        assert browser.get("/api/invoices/INV-2281").json()["variance"] == "150.00"


def test_a_decision_in_one_organisation_does_not_resolve_the_other(
    loaded_client, other_client
):
    other_client.post("/api/uploads", files=upload_payload(ALL_FILES))

    loaded_client.post(
        "/api/invoices/INV-2281/decision",
        json={"action": "approve_short_pay", "call_note": GOOD_NOTE},
    )

    assert loaded_client.get("/api/invoices/INV-2281").json()["status"] == "resolved"
    assert other_client.get("/api/invoices/INV-2281").json()["status"] == "overbilled"


def test_a_duplicate_pdf_is_only_a_duplicate_within_one_organisation(
    loaded_client, other_client
):
    mine = loaded_client.post(
        "/api/uploads", files=upload_payload(["invoice_INV-2281_PO-104.pdf"])
    )
    theirs = other_client.post(
        "/api/uploads", files=upload_payload(["invoice_INV-2281_PO-104.pdf"])
    )

    assert mine.json()["reports"][0]["outcome"] == "duplicate"
    assert theirs.json()["reports"][0]["outcome"] == "saved"


# ---------- joining an organisation ----------

def test_signup_with_an_organisation_name_creates_a_new_workspace(client):
    me = client.get("/api/auth/me").json()

    assert me["organisation_name"] == TEST_ORG_NAME
    assert me["organisation_invite_code"]


def test_an_invite_code_joins_the_existing_workspace(loaded_client, anon_client):
    code = loaded_client.get("/api/auth/me").json()["organisation_invite_code"]

    response = anon_client.post(
        "/api/auth/signup",
        json={
            "email": "colleague@example.com",
            "full_name": "New Colleague",
            "password": "a-colleague-password",
            "invite_code": code,
        },
    )

    assert response.status_code == 201
    assert response.json()["organisation_name"] == TEST_ORG_NAME
    # A colleague sees the team's work straight away — that is the point of sharing
    assert len(anon_client.get("/api/invoices").json()) == 3


def test_a_wrong_invite_code_is_refused_and_creates_nothing(anon_client, session):
    response = anon_client.post(
        "/api/auth/signup",
        json={
            "email": "nobody@example.com",
            "full_name": "Nobody",
            "password": "a-good-password",
            "invite_code": "not-a-real-code",
        },
    )

    assert response.status_code == 404
    assert response.json()["code"] == "INVALID_INVITE_CODE"
    assert session.scalar(select(UserRecord)) is None
    assert session.scalar(select(OrganisationRecord)) is None


@pytest.mark.parametrize(
    "payload",
    [
        {"organisation_name": "Acme", "invite_code": "abc123"},  # both
        {},  # neither
    ],
)
def test_signup_needs_exactly_one_of_a_name_or_a_code(anon_client, payload):
    response = anon_client.post(
        "/api/auth/signup",
        json={
            "email": "x@example.com",
            "full_name": "X",
            "password": "a-good-password",
            **payload,
        },
    )

    assert response.status_code == 422
    assert response.json()["code"] == "VALIDATION_ERROR"


# ---------- every row carries its organisation ----------

def test_uploaded_rows_are_stamped_with_the_organisation(loaded_client, session):
    user = session.scalar(select(UserRecord))
    invoices = list(session.scalars(select(InvoiceRecord)))

    assert len(invoices) == 3
    assert {invoice.org_id for invoice in invoices} == {user.org_id}
