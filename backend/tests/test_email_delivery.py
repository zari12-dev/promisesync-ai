"""What happens when the mail provider has a bad minute.

None of this shows up with EMAIL_BACKEND=console, which cannot fail. It all
starts mattering the day a real provider is switched on, which is exactly why
it is tested before that day rather than after it.
"""

import httpx
import pytest

from app.services import email as email_module
from app.services.email import (
    BACKOFF,
    EmailError,
    Message,
    deliver,
    is_really_sending,
    send,
)

NOTE = Message(to="someone@example.com", subject="Hello", body="A body.")


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch):
    """Retries, without the wait. The pauses are tested separately."""
    monkeypatch.setattr(email_module, "BACKOFF", (0, 0))


@pytest.fixture
def resend(monkeypatch):
    from app.core.config import settings

    monkeypatch.setattr(settings, "email_backend", "resend")
    monkeypatch.setattr(settings, "resend_api_key", "re_test_key")
    monkeypatch.setattr(settings, "email_from", "noreply@example.com")


def transport(*responses):
    """An httpx client that answers with the given statuses in turn."""
    calls = {"n": 0}

    def handler(request):
        index = min(calls["n"], len(responses) - 1)
        calls["n"] += 1
        outcome = responses[index]
        if isinstance(outcome, Exception):
            raise outcome
        return httpx.Response(outcome, json={"id": "sent"})

    return httpx.Client(transport=httpx.MockTransport(handler)), calls


# ---------- deliver never throws ----------

def test_deliver_reports_failure_instead_of_raising(resend, monkeypatch):
    monkeypatch.setattr(
        email_module, "_resend",
        lambda *a, **k: (_ for _ in ()).throw(EmailError("nope")),
    )
    assert deliver(NOTE) is False


def test_deliver_reports_success(resend, monkeypatch):
    monkeypatch.setattr(email_module, "_resend", lambda *a, **k: None)
    assert deliver(NOTE) is True


def test_send_still_raises_so_scripts_can_see_why(resend, monkeypatch):
    monkeypatch.setattr(
        email_module, "_resend",
        lambda *a, **k: (_ for _ in ()).throw(EmailError("bad key")),
    )
    with pytest.raises(EmailError, match="bad key"):
        send(NOTE)


# ---------- the enumeration leak ----------

def test_a_failing_provider_does_not_reveal_who_has_an_account(
    anon_client, monkeypatch
):
    """The one that matters.

    /password/forgot answers 202 whether or not the address has an account.
    If a failed send raised, a real address would 500 and an unknown one
    would 202 — turning the mail provider into an account oracle.
    """
    monkeypatch.setattr(
        "app.services.accounts.deliver",
        lambda message: (_ for _ in ()).throw(EmailError("provider down")),
    )

    known = anon_client.post(
        "/api/auth/password/forgot", json={"email": "reviewer@example.com"}
    )
    unknown = anon_client.post(
        "/api/auth/password/forgot", json={"email": "nobody@example.com"}
    )

    assert known.status_code == unknown.status_code == 202
    assert known.json() == unknown.json()


def test_a_down_provider_still_answers_the_same(anon_client, monkeypatch):
    """Same again, but through the real deliver() rather than a raising stub."""
    monkeypatch.setattr(
        email_module, "_resend",
        lambda *a, **k: (_ for _ in ()).throw(EmailError("502")),
    )
    from app.core.config import settings

    monkeypatch.setattr(settings, "email_backend", "resend")
    monkeypatch.setattr(settings, "resend_api_key", "re_test")

    known = anon_client.post(
        "/api/auth/password/forgot", json={"email": "reviewer@example.com"}
    )
    assert known.status_code == 202


# ---------- retries ----------

def test_a_blip_is_retried(resend):
    client, calls = transport(503, 200)
    send(NOTE, client=client)
    assert calls["n"] == 2, "a 503 should have been tried again"


def test_a_timeout_is_retried(resend):
    client, calls = transport(httpx.ConnectTimeout("too slow"), 200)
    send(NOTE, client=client)
    assert calls["n"] == 2


def test_a_bad_key_is_not_retried(resend):
    """401 means the key is wrong. Asking four more times will not fix it."""
    client, calls = transport(401)
    with pytest.raises(EmailError):
        send(NOTE, client=client)
    assert calls["n"] == 1


def test_an_unverified_sender_is_not_retried(resend):
    """422 is Resend's answer to a From domain it does not know."""
    client, calls = transport(422)
    with pytest.raises(EmailError):
        send(NOTE, client=client)
    assert calls["n"] == 1


def test_it_gives_up_rather_than_retrying_for_ever(resend):
    client, calls = transport(503)
    with pytest.raises(EmailError):
        send(NOTE, client=client)
    assert calls["n"] == len(BACKOFF) + 1


def test_the_error_names_the_likely_cause(resend):
    client, _ = transport(403)
    with pytest.raises(EmailError, match="API key"):
        send(NOTE, client=client)


# ---------- approval survives a bad provider ----------

def test_an_approved_company_stays_approved_when_the_email_fails(
    client, anon_client, monkeypatch, session
):
    """A provider outage must not un-admit a company."""
    from app.core.config import settings
    from app.models.access_request import APPROVED, AccessRequestRecord
    from app.models.organisation import OrganisationRecord
    from sqlalchemy import select

    monkeypatch.setattr(settings, "admin_emails", "reviewer@example.com")
    monkeypatch.setattr(
        "app.services.access_requests.deliver", lambda message: False
    )

    anon_client.post("/api/access-requests", json={
        "full_name": "Priya Raman",
        "organisation_name": "Harbour Freight Ltd",
        "email": "priya@harbour-freight.example",
        "note": None,
    })
    request_id = client.get("/api/access-requests").json()[0]["id"]

    response = client.post(f"/api/access-requests/{request_id}/approve")

    assert response.status_code == 200, "the approval must stand"
    body = response.json()
    assert body["email_sent"] is False, "and must admit the email did not go"
    assert body["invite_code"], "so the code can be passed on by hand"

    assert session.get(AccessRequestRecord, request_id).status == APPROVED
    assert session.scalar(
        select(OrganisationRecord).where(
            OrganisationRecord.name == "Harbour Freight Ltd"
        )
    ) is not None


def test_a_working_provider_is_reported_as_working(client, anon_client, monkeypatch):
    from app.core.config import settings

    monkeypatch.setattr(settings, "admin_emails", "reviewer@example.com")
    monkeypatch.setattr(
        "app.services.access_requests.deliver", lambda message: True
    )

    anon_client.post("/api/access-requests", json={
        "full_name": "Priya Raman",
        "organisation_name": "Harbour Freight Ltd",
        "email": "priya@harbour-freight.example",
        "note": None,
    })
    request_id = client.get("/api/access-requests").json()[0]["id"]

    body = client.post(f"/api/access-requests/{request_id}/approve").json()
    assert body["email_sent"] is True


# ---------- configuration ----------

def test_an_unknown_backend_is_refused_by_name(monkeypatch):
    from app.core.config import settings

    monkeypatch.setattr(settings, "email_backend", "mailgun")
    with pytest.raises(EmailError, match="mailgun"):
        send(NOTE)


def test_resend_without_a_key_says_so(monkeypatch):
    from app.core.config import settings

    monkeypatch.setattr(settings, "email_backend", "resend")
    monkeypatch.setattr(settings, "resend_api_key", "")
    with pytest.raises(EmailError, match="RESEND_API_KEY"):
        send(NOTE)


def test_smtp_without_a_host_says_so(monkeypatch):
    from app.core.config import settings

    monkeypatch.setattr(settings, "email_backend", "smtp")
    monkeypatch.setattr(settings, "smtp_host", "")
    with pytest.raises(EmailError, match="SMTP_HOST"):
        send(NOTE)


def test_console_is_not_really_sending(monkeypatch):
    from app.core.config import settings

    monkeypatch.setattr(settings, "email_backend", "console")
    assert is_really_sending() is False
    assert deliver(NOTE) is True, "console always succeeds"


def test_resend_counts_as_really_sending(resend):
    assert is_really_sending() is True
