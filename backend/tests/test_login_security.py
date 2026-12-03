"""Guessing passwords, weak passwords, and changing your own.

The login endpoint is the one door into every organisation's books, so these
cover the things that make guessing at it expensive.
"""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core.security import (
    MAX_FAILURES_PER_ADDRESS,
    MAX_FAILURES_PER_EMAIL,
    verify_password,
)
from app.main import app as fastapi_app
from app.models.login_attempt import LoginAttemptRecord
from app.models.user import UserRecord, UserSessionRecord
from tests.conftest import TEST_USER_EMAIL, TEST_USER_PASSWORD

NEW_PASSWORD = "fresh-secret-phrase-77"


def wrong_login(browser, email: str = TEST_USER_EMAIL):
    return browser.post(
        "/api/auth/login", json={"email": email, "password": "definitely-not-it"}
    )


# ---------- slowing down guessing ----------

def test_repeated_wrong_passwords_eventually_get_locked_out(client):
    client.post("/api/auth/logout")

    for attempt in range(MAX_FAILURES_PER_EMAIL):
        assert wrong_login(client).status_code == 401, f"attempt {attempt} should still be 401"

    locked = wrong_login(client)
    assert locked.status_code == 429
    assert locked.json()["code"] == "TOO_MANY_ATTEMPTS"


def test_lockout_also_blocks_the_right_password(client):
    """Otherwise the limit only inconveniences the real owner's typos."""
    client.post("/api/auth/logout")
    for _ in range(MAX_FAILURES_PER_EMAIL):
        wrong_login(client)

    response = client.post(
        "/api/auth/login", json={"email": TEST_USER_EMAIL, "password": TEST_USER_PASSWORD}
    )

    assert response.status_code == 429


def test_one_address_cannot_work_through_many_accounts(anon_client):
    """A different email each time keeps the per-email count low, so the
    per-address limit is what has to stop it."""
    for index in range(MAX_FAILURES_PER_ADDRESS):
        response = wrong_login(anon_client, email=f"victim{index}@example.com")
        assert response.status_code == 401

    response = wrong_login(anon_client, email="one-more@example.com")
    assert response.status_code == 429


def test_signing_in_properly_clears_the_failures(client, session):
    client.post("/api/auth/logout")
    for _ in range(MAX_FAILURES_PER_EMAIL - 1):
        wrong_login(client)

    ok = client.post(
        "/api/auth/login", json={"email": TEST_USER_EMAIL, "password": TEST_USER_PASSWORD}
    )
    assert ok.status_code == 200

    failures = session.scalars(
        select(LoginAttemptRecord).where(LoginAttemptRecord.successful.is_(False))
    ).all()
    assert failures == []

    # So the next typo starts from zero rather than tripping the limit
    client.post("/api/auth/logout")
    assert wrong_login(client).status_code == 401


def test_attempts_are_recorded_without_the_password(client, session):
    client.post("/api/auth/logout")
    wrong_login(client)

    attempt = session.scalar(
        select(LoginAttemptRecord).where(LoginAttemptRecord.successful.is_(False))
    )
    assert attempt.email == TEST_USER_EMAIL
    assert attempt.ip_address
    assert not hasattr(attempt, "password")


# ---------- weak passwords ----------

@pytest.mark.parametrize(
    "password, because",
    [
        ("password", "commonly guessed"),
        ("short", "at least 8"),
        ("aaaaaaaaaa", "too few different"),
        ("newbie-123", "email address"),  # email below is newbie@example.com
    ],
)
def test_signup_refuses_a_weak_password(anon_client, password, because):
    response = anon_client.post(
        "/api/auth/signup",
        json={
            "email": "newbie@example.com",
            "full_name": "New Bie",
            "password": password,
            "organisation_name": "New Bie Ltd",
        },
    )

    assert response.status_code == 422
    body = response.json()
    assert body["code"] in {"WEAK_PASSWORD", "VALIDATION_ERROR"}
    assert because in body["detail"]


def test_a_decent_password_is_accepted(anon_client):
    response = anon_client.post(
        "/api/auth/signup",
        json={
            "email": "newbie@example.com",
            "full_name": "New Bie",
            "password": "a-perfectly-fine-password",
            "organisation_name": "New Bie Ltd",
        },
    )

    assert response.status_code == 201


# ---------- changing your own password ----------

def test_changing_password_needs_the_current_one(client):
    response = client.post(
        "/api/auth/password",
        json={"current_password": "not-the-real-one", "new_password": NEW_PASSWORD},
    )

    assert response.status_code == 403
    assert response.json()["code"] == "WRONG_PASSWORD"


def test_the_new_password_must_also_be_decent(client):
    response = client.post(
        "/api/auth/password",
        json={"current_password": TEST_USER_PASSWORD, "new_password": "password"},
    )

    assert response.status_code == 422
    assert response.json()["code"] == "WEAK_PASSWORD"


def test_changing_the_password_takes_effect(client, session):
    response = client.post(
        "/api/auth/password",
        json={"current_password": TEST_USER_PASSWORD, "new_password": NEW_PASSWORD},
    )
    assert response.status_code == 200

    user = session.scalar(select(UserRecord))
    session.refresh(user)
    assert verify_password(NEW_PASSWORD, user.password_hash)
    assert not verify_password(TEST_USER_PASSWORD, user.password_hash)

    # The old one no longer gets you in, the new one does
    client.post("/api/auth/logout")
    assert client.post(
        "/api/auth/login", json={"email": TEST_USER_EMAIL, "password": TEST_USER_PASSWORD}
    ).status_code == 401
    assert client.post(
        "/api/auth/login", json={"email": TEST_USER_EMAIL, "password": NEW_PASSWORD}
    ).status_code == 200


def test_changing_the_password_signs_other_browsers_out(client, session):
    """A password is often changed because it may have leaked. Leaving the
    other sessions alive would defeat the point."""
    other_browser = TestClient(fastapi_app)
    signed_in = other_browser.post(
        "/api/auth/login", json={"email": TEST_USER_EMAIL, "password": TEST_USER_PASSWORD}
    )
    assert signed_in.status_code == 200
    assert other_browser.get("/api/auth/me").status_code == 200

    client.post(
        "/api/auth/password",
        json={"current_password": TEST_USER_PASSWORD, "new_password": NEW_PASSWORD},
    )

    assert other_browser.get("/api/auth/me").status_code == 401
    # But the browser that made the change stays signed in
    assert client.get("/api/auth/me").status_code == 200
    assert len(list(session.scalars(select(UserSessionRecord)))) == 1


def test_changing_a_password_needs_a_session(anon_client):
    response = anon_client.post(
        "/api/auth/password",
        json={"current_password": "whatever", "new_password": NEW_PASSWORD},
    )

    assert response.status_code == 401
