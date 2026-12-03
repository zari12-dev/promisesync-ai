"""Accounts, sign-in sessions, and that the API is actually shut to strangers."""

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from app.core.security import SESSION_COOKIE, hash_token, verify_password
from app.models.user import UserRecord, UserSessionRecord
from tests.conftest import (
    TEST_USER,
    TEST_USER_EMAIL,
    TEST_USER_NAME,
    TEST_USER_PASSWORD,
    upload_payload,
)

NEW_USER = {
    "email": "someone@example.com",
    "full_name": "Someone Else",
    "password": "another-good-password",
    "organisation_name": "Someone Ltd",
}


# ---------- signup ----------

def test_signup_creates_an_account_and_signs_straight_in(anon_client):
    response = anon_client.post("/api/auth/signup", json=NEW_USER)

    assert response.status_code == 201
    body = response.json()
    assert body["email"] == "someone@example.com"
    assert body["full_name"] == "Someone Else"
    assert "password" not in body
    assert "password_hash" not in body

    # The cookie is set and cannot be read by page scripts
    cookie = response.headers["set-cookie"]
    assert SESSION_COOKIE in cookie
    assert "HttpOnly" in cookie
    assert "SameSite=lax" in cookie.replace("samesite", "SameSite")

    # And the session really works
    assert anon_client.get("/api/auth/me").json()["email"] == "someone@example.com"


def test_the_password_is_hashed_never_stored_as_typed(anon_client, session):
    anon_client.post("/api/auth/signup", json=NEW_USER)

    user = session.scalar(select(UserRecord).where(UserRecord.email == NEW_USER["email"]))
    assert user.password_hash != NEW_USER["password"]
    assert user.password_hash.startswith("$argon2id$")
    assert verify_password(NEW_USER["password"], user.password_hash)


def test_only_the_hash_of_the_session_token_is_stored(anon_client, session):
    response = anon_client.post("/api/auth/signup", json=NEW_USER)
    raw_token = response.cookies[SESSION_COOKIE]

    stored = list(session.scalars(select(UserSessionRecord)))
    assert len(stored) == 1
    assert stored[0].token_hash != raw_token
    assert stored[0].token_hash == hash_token(raw_token)


def test_the_same_email_cannot_be_taken_twice(client):
    response = client.post("/api/auth/signup", json=TEST_USER)

    assert response.status_code == 409
    assert response.json()["code"] == "EMAIL_TAKEN"


def test_email_is_matched_without_case(anon_client):
    anon_client.post("/api/auth/signup", json=NEW_USER)
    response = anon_client.post(
        "/api/auth/signup", json={**NEW_USER, "email": "SOMEONE@Example.COM"}
    )

    assert response.status_code == 409


@pytest.mark.parametrize(
    "payload, field",
    [
        ({**NEW_USER, "email": "not-an-email"}, "email"),
        ({**NEW_USER, "password": "short"}, "password"),
        ({**NEW_USER, "full_name": ""}, "full_name"),
    ],
)
def test_signup_rejects_bad_input(anon_client, payload, field):
    response = anon_client.post("/api/auth/signup", json=payload)

    assert response.status_code == 422
    assert response.json()["code"] == "VALIDATION_ERROR"
    assert field in response.json()["detail"]


# ---------- login ----------

def test_login_with_the_right_password_works(client):
    client.post("/api/auth/logout")
    response = client.post(
        "/api/auth/login", json={"email": TEST_USER_EMAIL, "password": TEST_USER_PASSWORD}
    )

    assert response.status_code == 200
    assert response.json()["full_name"] == TEST_USER_NAME
    assert client.get("/api/auth/me").status_code == 200


def test_login_is_case_insensitive_on_the_email(client):
    client.post("/api/auth/logout")
    response = client.post(
        "/api/auth/login",
        json={"email": TEST_USER_EMAIL.upper(), "password": TEST_USER_PASSWORD},
    )

    assert response.status_code == 200


@pytest.mark.parametrize(
    "email, password",
    [
        (TEST_USER_EMAIL, "the-wrong-password"),
        ("nobody@example.com", TEST_USER_PASSWORD),
    ],
)
def test_a_wrong_email_and_a_wrong_password_look_identical(anon_client, client, email, password):
    """The reply must not reveal which emails are registered."""
    client.post("/api/auth/logout")
    response = client.post("/api/auth/login", json={"email": email, "password": password})

    assert response.status_code == 401
    assert response.json() == {
        "detail": "That email and password do not match.",
        "code": "BAD_CREDENTIALS",
    }


# ---------- sessions ----------

def test_logout_deletes_the_session_row_not_just_the_cookie(client, session):
    assert len(list(session.scalars(select(UserSessionRecord)))) == 1

    response = client.post("/api/auth/logout")

    assert response.status_code == 204
    assert list(session.scalars(select(UserSessionRecord))) == []
    assert client.get("/api/auth/me").status_code == 401


def test_an_expired_session_stops_working(client, session):
    record = session.scalar(select(UserSessionRecord))
    record.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
    session.commit()

    assert client.get("/api/auth/me").status_code == 401


def test_a_made_up_token_is_not_accepted(anon_client):
    anon_client.cookies.set(SESSION_COOKIE, "a-token-nobody-ever-issued")

    assert anon_client.get("/api/auth/me").status_code == 401


def test_signing_in_twice_gives_two_independent_sessions(anon_client, session):
    anon_client.post("/api/auth/signup", json=NEW_USER)
    anon_client.post(
        "/api/auth/login",
        json={"email": NEW_USER["email"], "password": NEW_USER["password"]},
    )

    assert len(list(session.scalars(select(UserSessionRecord)))) == 2


# ---------- the API is shut to strangers ----------

@pytest.mark.parametrize(
    "method, path",
    [
        ("get", "/api/invoices"),
        ("get", "/api/invoices/INV-2281"),
        ("post", "/api/invoices/INV-2281/decision"),
        ("get", "/api/purchase-orders"),
        ("get", "/api/deals"),
        ("get", "/api/audit"),
        ("get", "/api/stats"),
        ("get", "/api/auth/me"),
    ],
)
def test_every_data_route_needs_a_session(anon_client, method, path):
    response = getattr(anon_client, method)(path, **({"json": {}} if method == "post" else {}))

    assert response.status_code == 401
    assert response.json() == {"detail": "Sign in to continue.", "code": "NOT_AUTHENTICATED"}


def test_upload_needs_a_session(anon_client):
    response = anon_client.post("/api/uploads", files=upload_payload(["po_export_ERP.csv"]))

    assert response.status_code == 401
    assert response.json()["code"] == "NOT_AUTHENTICATED"


def test_health_stays_public(anon_client):
    """Monitoring must not need a login."""
    response = anon_client.get("/health")

    assert response.status_code == 200
    assert response.json()["status"] == "ok"


# ---------- decisions are attributed to the signed-in user ----------

def test_a_decision_is_recorded_against_whoever_is_signed_in(loaded_client, session):
    response = loaded_client.post(
        "/api/invoices/INV-2281/decision",
        json={"action": "approve_short_pay", "call_note": "Checked with Acme, short-paying."},
    )

    assert response.status_code == 200
    decision = response.json()["decision"]
    assert decision["decided_by"] == TEST_USER_NAME

    user = session.scalar(select(UserRecord))
    from app.models.decision import DecisionRecord

    saved = session.scalar(select(DecisionRecord))
    assert saved.decided_by_user_id == user.id


def test_a_client_cannot_record_a_decision_under_another_name(loaded_client):
    """decided_by is not accepted from the request body."""
    response = loaded_client.post(
        "/api/invoices/INV-2281/decision",
        json={
            "action": "approve_short_pay",
            "call_note": "Trying to sign this as somebody else.",
            "decided_by": "Someone Important",
        },
    )

    assert response.status_code == 200
    assert response.json()["decision"]["decided_by"] == TEST_USER_NAME
