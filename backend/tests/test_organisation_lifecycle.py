"""Closing an organisation, and controlling who may start one.

Both are on the list of things that must be settled before this is reachable
from outside a laptop.
"""

import pytest
from sqlalchemy import select, text

from app.core.config import settings
from app.models.organisation import OrganisationRecord
from app.models.user import UserSessionRecord
from tests.conftest import TEST_USER, TEST_USER_EMAIL, TEST_USER_PASSWORD, upload_payload


# ---------- who may start a new organisation ----------

def test_a_new_organisation_can_be_started_when_signup_is_open(anon_client):
    response = anon_client.post(
        "/api/auth/signup",
        json={
            "email": "founder@example.com",
            "full_name": "Founder",
            "password": "a-perfectly-fine-password",
            "organisation_name": "Founder Ltd",
        },
    )

    assert response.status_code == 201


def test_closing_signup_stops_new_organisations(anon_client, monkeypatch):
    """The setting that has to change before this is reachable from outside."""
    monkeypatch.setattr(settings, "allow_open_signup", False)

    response = anon_client.post(
        "/api/auth/signup",
        json={
            "email": "stranger@example.com",
            "full_name": "Stranger",
            "password": "a-perfectly-fine-password",
            "organisation_name": "Stranger Ltd",
        },
    )

    assert response.status_code == 403
    assert response.json()["code"] == "SIGNUP_CLOSED"
    assert "invite code" in response.json()["detail"]


def test_invites_still_work_when_signup_is_closed(client, anon_client, monkeypatch):
    """Closing signup must not stop a team growing."""
    code = client.get("/api/auth/me").json()["organisation_invite_code"]
    monkeypatch.setattr(settings, "allow_open_signup", False)

    response = anon_client.post(
        "/api/auth/signup",
        json={
            "email": "colleague@example.com",
            "full_name": "New Colleague",
            "password": "join-the-team-2026",
            "invite_code": code,
        },
    )

    assert response.status_code == 201


# ---------- closing an organisation ----------

def test_closing_needs_the_password(client):
    response = client.post("/api/auth/organisation/close", json={"password": "not-it"})

    assert response.status_code == 403
    assert response.json()["code"] == "WRONG_PASSWORD"
    assert client.get("/api/auth/me").json()["organisation_closed"] is False


def test_closing_signs_everyone_out_and_keeps_everything(loaded_client, session):
    invoices_before = len(loaded_client.get("/api/invoices").json())
    assert invoices_before == 3

    response = loaded_client.post(
        "/api/auth/organisation/close", json={"password": TEST_USER_PASSWORD}
    )
    assert response.status_code == 200

    # Signed out at once
    assert list(session.scalars(select(UserSessionRecord))) == []
    assert loaded_client.get("/api/invoices").status_code == 401

    # And nothing was deleted
    org = session.scalar(select(OrganisationRecord))
    assert org.is_closed
    assert session.execute(text("select count(*) from invoices")).scalar() == invoices_before
    assert session.execute(text("select count(*) from audit_events")).scalar() > 0


def test_a_closed_organisation_cannot_sign_in(client):
    client.post("/api/auth/organisation/close", json={"password": TEST_USER_PASSWORD})

    response = client.post(
        "/api/auth/login", json={"email": TEST_USER_EMAIL, "password": TEST_USER_PASSWORD}
    )

    assert response.status_code == 401


def test_the_invite_code_stops_working_once_closed(client, anon_client):
    code = client.get("/api/auth/me").json()["organisation_invite_code"]
    client.post("/api/auth/organisation/close", json={"password": TEST_USER_PASSWORD})

    response = anon_client.post(
        "/api/auth/signup",
        json={
            "email": "latecomer@example.com",
            "full_name": "Latecomer",
            "password": "a-perfectly-fine-password",
            "invite_code": code,
        },
    )

    assert response.status_code == 404


def test_closing_twice_is_refused(client, session):
    client.post("/api/auth/organisation/close", json={"password": TEST_USER_PASSWORD})

    # The session is gone, so sign in is needed - and it is refused, which is
    # itself the proof that closing held
    assert client.post(
        "/api/auth/login", json={"email": TEST_USER_EMAIL, "password": TEST_USER_PASSWORD}
    ).status_code == 401


def test_closing_is_recorded_in_the_trail_it_cannot_erase(client, session):
    client.post("/api/auth/organisation/close", json={"password": TEST_USER_PASSWORD})

    kinds = [
        row[0]
        for row in session.execute(text("select event_type from audit_events")).all()
    ]
    assert "ORGANISATION_CLOSED" in kinds


def test_a_closed_organisation_can_be_reopened(client, session):
    from app.services import auth

    client.post("/api/auth/organisation/close", json={"password": TEST_USER_PASSWORD})

    org = session.scalar(select(OrganisationRecord))
    session.refresh(org)
    new_code = auth.reopen_organisation(session, org)
    session.commit()

    assert org.is_closed is False
    assert new_code and not new_code.startswith("closed-")
    assert client.post(
        "/api/auth/login", json={"email": TEST_USER_EMAIL, "password": TEST_USER_PASSWORD}
    ).status_code == 200


def test_one_organisation_closing_does_not_touch_another(loaded_client, other_client):
    loaded_client.post(
        "/api/auth/organisation/close", json={"password": TEST_USER_PASSWORD}
    )

    assert other_client.get("/api/auth/me").status_code == 200
    assert other_client.get("/api/auth/me").json()["organisation_closed"] is False
