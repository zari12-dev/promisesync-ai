"""Password reset and email verification.

A reset link is a way into an account, so these lean hard on the properties
that stop it being one for the wrong person.
"""

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from app.core.config import settings
from app.core.security import hash_token, verify_password
from app.models.email_token import RESET, VERIFY, EmailTokenRecord
from app.models.user import UserRecord, UserSessionRecord
from app.services import accounts
from app.services.email import Message
from tests.conftest import TEST_USER_EMAIL, TEST_USER_PASSWORD

NEW_PASSWORD = "a-brand-new-passphrase-42"


@pytest.fixture
def outbox(monkeypatch):
    """Catch what would have been emailed."""
    sent: list[Message] = []
    monkeypatch.setattr(
        accounts, "deliver", lambda message: (sent.append(message), True)[1]
    )
    return sent


def link_token(sent: list[Message]) -> str:
    assert sent, "nothing was emailed"
    body = sent[-1].body
    return body.split("token=")[1].split()[0].strip()


# ---------- asking for a link ----------

def test_a_reset_link_is_emailed(client, outbox):
    response = client.post("/api/auth/password/forgot", json={"email": TEST_USER_EMAIL})

    assert response.status_code == 202
    assert len(outbox) == 1
    assert outbox[0].to == TEST_USER_EMAIL
    assert "/reset-password?token=" in outbox[0].body


def test_an_unknown_address_gets_the_same_answer(client, outbox):
    """Otherwise this becomes a way to discover who has an account."""
    known = client.post("/api/auth/password/forgot", json={"email": TEST_USER_EMAIL})
    unknown = client.post("/api/auth/password/forgot", json={"email": "nobody@example.com"})

    assert known.status_code == unknown.status_code == 202
    assert known.json() == unknown.json()
    # And no mail went to the address that has no account
    assert [m.to for m in outbox] == [TEST_USER_EMAIL]


def test_asking_repeatedly_is_rate_limited(client, outbox):
    """It sends mail, so it cannot be an open tap."""
    from app.core.security import MAX_FAILURES_PER_EMAIL

    for _ in range(MAX_FAILURES_PER_EMAIL):
        client.post("/api/auth/password/forgot", json={"email": TEST_USER_EMAIL})

    response = client.post("/api/auth/password/forgot", json={"email": TEST_USER_EMAIL})
    assert response.status_code == 429


def test_asking_again_cancels_the_previous_link(client, outbox, session):
    """A link sent to an old mailbox must stop working."""
    client.post("/api/auth/password/forgot", json={"email": TEST_USER_EMAIL})
    first = link_token(outbox)
    client.post("/api/auth/password/forgot", json={"email": TEST_USER_EMAIL})
    second = link_token(outbox)

    assert first != second
    assert client.post(
        "/api/auth/password/reset", json={"token": first, "new_password": NEW_PASSWORD}
    ).status_code == 400
    assert client.post(
        "/api/auth/password/reset", json={"token": second, "new_password": NEW_PASSWORD}
    ).status_code == 200


def test_only_the_hash_of_the_link_is_stored(client, outbox, session):
    client.post("/api/auth/password/forgot", json={"email": TEST_USER_EMAIL})
    token = link_token(outbox)

    record = session.scalar(select(EmailTokenRecord))
    assert record.token_hash != token
    assert record.token_hash == hash_token(token)
    assert record.purpose == RESET


# ---------- using a link ----------

def test_resetting_changes_the_password_and_signs_in(client, outbox, session):
    client.post("/api/auth/password/forgot", json={"email": TEST_USER_EMAIL})
    token = link_token(outbox)

    response = client.post(
        "/api/auth/password/reset", json={"token": token, "new_password": NEW_PASSWORD}
    )

    assert response.status_code == 200
    assert response.json()["email"] == TEST_USER_EMAIL

    user = session.scalar(select(UserRecord).where(UserRecord.email == TEST_USER_EMAIL))
    session.refresh(user)
    assert verify_password(NEW_PASSWORD, user.password_hash)
    assert not verify_password(TEST_USER_PASSWORD, user.password_hash)


def test_resetting_signs_every_other_session_out(client, outbox, session):
    """Resetting usually means someone else may have had the old password."""
    before = len(list(session.scalars(select(UserSessionRecord))))
    assert before >= 1

    client.post("/api/auth/password/forgot", json={"email": TEST_USER_EMAIL})
    client.post(
        "/api/auth/password/reset",
        json={"token": link_token(outbox), "new_password": NEW_PASSWORD},
    )

    # Only the session created by the reset itself remains
    assert len(list(session.scalars(select(UserSessionRecord)))) == 1


def test_a_link_works_only_once(client, outbox):
    client.post("/api/auth/password/forgot", json={"email": TEST_USER_EMAIL})
    token = link_token(outbox)

    assert client.post(
        "/api/auth/password/reset", json={"token": token, "new_password": NEW_PASSWORD}
    ).status_code == 200
    assert client.post(
        "/api/auth/password/reset", json={"token": token, "new_password": "yet-another-one-55"}
    ).status_code == 400


def test_an_expired_link_is_refused(client, outbox, session):
    client.post("/api/auth/password/forgot", json={"email": TEST_USER_EMAIL})
    token = link_token(outbox)

    record = session.scalar(select(EmailTokenRecord))
    record.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
    session.commit()

    assert client.post(
        "/api/auth/password/reset", json={"token": token, "new_password": NEW_PASSWORD}
    ).status_code == 400


def test_a_made_up_link_is_refused(client):
    response = client.post(
        "/api/auth/password/reset",
        json={"token": "never-issued-by-anyone", "new_password": NEW_PASSWORD},
    )

    assert response.status_code == 400
    assert response.json()["code"] == "INVALID_RESET_LINK"


def test_a_weak_new_password_is_refused_without_spending_the_link(client, outbox):
    client.post("/api/auth/password/forgot", json={"email": TEST_USER_EMAIL})
    token = link_token(outbox)

    weak = client.post(
        "/api/auth/password/reset", json={"token": token, "new_password": "password"}
    )
    assert weak.status_code == 422
    assert weak.json()["code"] == "WEAK_PASSWORD"

    # The link still works, so a typo does not cost them the email
    assert client.post(
        "/api/auth/password/reset", json={"token": token, "new_password": NEW_PASSWORD}
    ).status_code == 200


def test_a_closed_organisation_gets_no_reset_link(client, outbox):
    client.post("/api/auth/organisation/close", json={"password": TEST_USER_PASSWORD})
    outbox.clear()

    response = client.post("/api/auth/password/forgot", json={"email": TEST_USER_EMAIL})

    assert response.status_code == 202  # same answer as always
    assert outbox == []  # but nothing was sent


# ---------- confirming an address ----------

def test_an_address_starts_unconfirmed(client):
    assert client.get("/api/auth/me").json()["email_verified"] is False


def test_the_confirmation_link_works(client, outbox, session):
    client.post("/api/auth/email/verify/resend")
    token = link_token(outbox)

    response = client.post("/api/auth/email/verify", json={"token": token})

    assert response.status_code == 200
    assert response.json()["email_verified"] is True
    record = session.scalar(
        select(EmailTokenRecord).where(EmailTokenRecord.purpose == VERIFY)
    )
    assert record.used_at is not None


def test_confirming_twice_is_refused(client, outbox):
    client.post("/api/auth/email/verify/resend")
    client.post("/api/auth/email/verify", json={"token": link_token(outbox)})

    assert client.post("/api/auth/email/verify/resend").status_code == 409


def test_a_reset_link_cannot_confirm_an_address(client, outbox):
    """The purposes are separate, so one kind of link cannot do the other's job."""
    client.post("/api/auth/password/forgot", json={"email": TEST_USER_EMAIL})
    reset_token = link_token(outbox)

    assert client.post(
        "/api/auth/email/verify", json={"token": reset_token}
    ).status_code == 400


# ---------- the backend that sends nothing ----------

def test_nothing_is_sent_by_default(monkeypatch):
    """So the flow works on a laptop with no provider signed up for."""
    from app.services import email

    monkeypatch.setattr(settings, "email_backend", "console")
    assert email.is_really_sending() is False
    assert email.send(Message(to="x@example.com", subject="s", body="b")) == "console"


def test_an_unknown_backend_is_refused(monkeypatch):
    from app.services import email

    monkeypatch.setattr(settings, "email_backend", "pigeon")
    with pytest.raises(email.EmailError, match="not one this build knows"):
        email.send(Message(to="x@example.com", subject="s", body="b"))
