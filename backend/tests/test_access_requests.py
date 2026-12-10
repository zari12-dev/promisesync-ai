"""The front door for companies nobody has invited.

With open signup off, an invite code is the only way in, and a company that
has never heard of us has nobody to get one from. These cover the route that
closes that gap — and, as much as anything, that it cannot be used to let
yourself in.
"""

import pytest
from sqlalchemy import select

from app.models.access_request import APPROVED, DECLINED, PENDING, AccessRequestRecord
from app.models.organisation import OrganisationRecord
from app.services import access_requests
from tests.conftest import TEST_USER_EMAIL, TEST_USER_PASSWORD

REQUEST = {
    "full_name": "Priya Raman",
    "organisation_name": "Harbour Freight Ltd",
    "email": "priya@harbour-freight.example",
    "note": "We pay about 400 supplier invoices a month.",
}


@pytest.fixture
def admin_client(client, monkeypatch):
    """The test reviewer, promoted to admin by configuration."""
    from app.core.config import settings

    monkeypatch.setattr(settings, "admin_emails", TEST_USER_EMAIL)
    return client


# ---------- asking ----------

def test_anyone_can_ask_to_be_let_in(anon_client):
    response = anon_client.post("/api/access-requests", json=REQUEST)

    assert response.status_code == 202
    assert "approved" in response.json()["detail"]


def test_asking_creates_no_account_and_no_organisation(anon_client, session):
    anon_client.post("/api/access-requests", json=REQUEST)

    # Nothing exists yet but the request itself
    assert session.scalar(
        select(OrganisationRecord).where(
            OrganisationRecord.name == "Harbour Freight Ltd"
        )
    ) is None

    record = session.scalar(select(AccessRequestRecord))
    assert record.status == PENDING
    assert record.invite_code is None
    assert record.org_id is None


def test_asking_twice_updates_the_one_request(anon_client, session):
    anon_client.post("/api/access-requests", json=REQUEST)
    anon_client.post(
        "/api/access-requests",
        json={**REQUEST, "organisation_name": "Harbour Freight International"},
    )

    records = list(session.scalars(select(AccessRequestRecord)))
    assert len(records) == 1, "a reviewer should see one row per company"
    assert records[0].organisation_name == "Harbour Freight International"


def test_the_same_address_in_a_different_case_is_the_same_person(
    anon_client, session
):
    anon_client.post("/api/access-requests", json=REQUEST)
    anon_client.post(
        "/api/access-requests",
        json={**REQUEST, "email": "PRIYA@Harbour-Freight.Example"},
    )

    assert len(list(session.scalars(select(AccessRequestRecord)))) == 1


def test_one_address_cannot_flood_the_queue(anon_client, session):
    for i in range(access_requests.MAX_PER_IP_PER_HOUR):
        r = anon_client.post(
            "/api/access-requests", json={**REQUEST, "email": f"p{i}@a.example"}
        )
        assert r.status_code == 202

    blocked = anon_client.post(
        "/api/access-requests", json={**REQUEST, "email": "one-too-many@a.example"}
    )
    assert blocked.status_code == 429


def test_the_form_refuses_nonsense(anon_client):
    assert anon_client.post(
        "/api/access-requests", json={**REQUEST, "email": "not-an-address"}
    ).status_code == 422
    assert anon_client.post(
        "/api/access-requests", json={**REQUEST, "organisation_name": ""}
    ).status_code == 422


# ---------- who may look ----------

def test_a_stranger_cannot_read_the_queue(anon_client):
    assert anon_client.get("/api/access-requests").status_code == 401


def test_an_ordinary_customer_cannot_read_the_queue(client):
    """Signed in, but not an admin.

    404, not 403: to everybody else the route does not exist.
    """
    assert client.get("/api/access-requests").status_code == 404


def test_an_ordinary_customer_cannot_approve_anything(client, anon_client):
    anon_client.post("/api/access-requests", json=REQUEST)

    assert client.post("/api/access-requests/1/approve").status_code == 404


def test_nobody_is_admin_when_the_setting_is_empty(client, monkeypatch):
    """An empty setting must mean nobody, never everybody."""
    from app.core.config import settings

    monkeypatch.setattr(settings, "admin_emails", "")
    assert client.get("/api/access-requests").status_code == 404


def test_an_admin_sees_the_queue(admin_client, anon_client):
    anon_client.post("/api/access-requests", json=REQUEST)

    response = admin_client.get("/api/access-requests")
    assert response.status_code == 200
    rows = response.json()
    assert len(rows) == 1
    assert rows[0]["organisation_name"] == "Harbour Freight Ltd"
    assert rows[0]["status"] == PENDING


def test_the_queue_can_be_narrowed_to_what_is_waiting(admin_client, anon_client):
    anon_client.post("/api/access-requests", json=REQUEST)
    anon_client.post(
        "/api/access-requests", json={**REQUEST, "email": "second@a.example"}
    )
    first = admin_client.get("/api/access-requests").json()[0]["id"]
    admin_client.post(f"/api/access-requests/{first}/decline", json={})

    waiting = admin_client.get("/api/access-requests?status=pending").json()
    assert len(waiting) == 1


# ---------- approving ----------

def test_approving_creates_the_organisation_and_returns_its_code(
    admin_client, anon_client, session
):
    anon_client.post("/api/access-requests", json=REQUEST)
    request_id = admin_client.get("/api/access-requests").json()[0]["id"]

    response = admin_client.post(f"/api/access-requests/{request_id}/approve")

    assert response.status_code == 200
    body = response.json()
    assert body["organisation_name"] == "Harbour Freight Ltd"
    assert body["invite_code"]

    org = session.scalar(
        select(OrganisationRecord).where(
            OrganisationRecord.name == "Harbour Freight Ltd"
        )
    )
    assert org is not None
    assert org.invite_code == body["invite_code"]


def test_approving_creates_no_user_and_sets_no_password(
    admin_client, anon_client, session
):
    """They choose their own password. We never set one for anybody."""
    from app.models.user import UserRecord

    anon_client.post("/api/access-requests", json=REQUEST)
    request_id = admin_client.get("/api/access-requests").json()[0]["id"]
    admin_client.post(f"/api/access-requests/{request_id}/approve")

    assert session.scalar(
        select(UserRecord).where(UserRecord.email == REQUEST["email"])
    ) is None


def test_the_code_from_an_approval_actually_works(admin_client, anon_client):
    """The whole point: they can now get in."""
    anon_client.post("/api/access-requests", json=REQUEST)
    request_id = admin_client.get("/api/access-requests").json()[0]["id"]
    code = admin_client.post(
        f"/api/access-requests/{request_id}/approve"
    ).json()["invite_code"]

    joined = anon_client.post(
        "/api/auth/signup",
        json={
            "email": REQUEST["email"],
            "full_name": REQUEST["full_name"],
            "password": "a-password-of-their-own",
            "invite_code": code,
        },
    )
    assert joined.status_code == 201, joined.text
    assert joined.json()["email"] == REQUEST["email"]


def test_the_code_still_works_when_new_organisations_are_closed(
    admin_client, anon_client, monkeypatch
):
    """Approval must not depend on open signup — that is the whole point."""
    from app.core.config import settings

    monkeypatch.setattr(settings, "allow_open_signup", False)

    anon_client.post("/api/access-requests", json=REQUEST)
    request_id = admin_client.get("/api/access-requests").json()[0]["id"]
    code = admin_client.post(
        f"/api/access-requests/{request_id}/approve"
    ).json()["invite_code"]

    joined = anon_client.post(
        "/api/auth/signup",
        json={
            "email": REQUEST["email"],
            "full_name": REQUEST["full_name"],
            "password": "a-password-of-their-own",
            "invite_code": code,
        },
    )
    assert joined.status_code == 201, joined.text


def test_approving_records_who_decided_it(admin_client, anon_client, session):
    anon_client.post("/api/access-requests", json=REQUEST)
    request_id = admin_client.get("/api/access-requests").json()[0]["id"]
    admin_client.post(f"/api/access-requests/{request_id}/approve")

    record = session.get(AccessRequestRecord, request_id)
    assert record.status == APPROVED
    assert record.decided_by == "Test Reviewer"
    assert record.decided_at is not None


def test_approving_lands_in_the_audit_trail(admin_client, anon_client, session):
    from app.models.audit_event import AuditEventRecord

    anon_client.post("/api/access-requests", json=REQUEST)
    request_id = admin_client.get("/api/access-requests").json()[0]["id"]
    admin_client.post(f"/api/access-requests/{request_id}/approve")

    event = session.scalar(
        select(AuditEventRecord).where(
            AuditEventRecord.event_type == "ORGANISATION_OPENED"
        )
    )
    assert event is not None
    assert "Harbour Freight Ltd" in event.message
    assert event.details["requested_by"] == REQUEST["email"]


def test_the_same_request_cannot_be_approved_twice(admin_client, anon_client):
    anon_client.post("/api/access-requests", json=REQUEST)
    request_id = admin_client.get("/api/access-requests").json()[0]["id"]

    assert admin_client.post(
        f"/api/access-requests/{request_id}/approve"
    ).status_code == 200
    again = admin_client.post(f"/api/access-requests/{request_id}/approve")
    assert again.status_code == 409, "a second approval would create a second org"


def test_approving_an_address_that_already_has_an_account_is_refused(
    admin_client, anon_client
):
    anon_client.post(
        "/api/access-requests", json={**REQUEST, "email": TEST_USER_EMAIL}
    )
    request_id = admin_client.get("/api/access-requests").json()[0]["id"]

    assert admin_client.post(
        f"/api/access-requests/{request_id}/approve"
    ).status_code == 409


def test_approving_something_that_does_not_exist(admin_client):
    assert admin_client.post("/api/access-requests/999/approve").status_code == 404


# ---------- declining ----------

def test_declining_records_the_reason_and_creates_nothing(
    admin_client, anon_client, session
):
    anon_client.post("/api/access-requests", json=REQUEST)
    request_id = admin_client.get("/api/access-requests").json()[0]["id"]

    response = admin_client.post(
        f"/api/access-requests/{request_id}/decline",
        json={"reason": "Not a fit for now."},
    )

    assert response.status_code == 204
    record = session.get(AccessRequestRecord, request_id)
    assert record.status == DECLINED
    assert record.decision_note == "Not a fit for now."
    assert record.invite_code is None
    assert session.scalar(
        select(OrganisationRecord).where(
            OrganisationRecord.name == "Harbour Freight Ltd"
        )
    ) is None


def test_a_declined_request_cannot_then_be_approved(admin_client, anon_client):
    anon_client.post("/api/access-requests", json=REQUEST)
    request_id = admin_client.get("/api/access-requests").json()[0]["id"]
    admin_client.post(f"/api/access-requests/{request_id}/decline", json={})

    assert admin_client.post(
        f"/api/access-requests/{request_id}/approve"
    ).status_code == 409


def test_declining_sends_nothing(admin_client, anon_client, monkeypatch):
    """A rejection email is noise, and confirms the address reached a queue."""
    sent = []
    monkeypatch.setattr(
        "app.services.access_requests.deliver",
        lambda m: (sent.append(m), True)[1],
    )

    anon_client.post("/api/access-requests", json=REQUEST)
    request_id = admin_client.get("/api/access-requests").json()[0]["id"]
    admin_client.post(f"/api/access-requests/{request_id}/decline", json={})

    to_them = [m for m in sent if m.to == REQUEST["email"]]
    assert to_them == [], "the person turned down hears nothing"


def test_approving_does_send(admin_client, anon_client, monkeypatch):
    sent = []
    monkeypatch.setattr(
        "app.services.access_requests.deliver",
        lambda m: (sent.append(m), True)[1],
    )

    anon_client.post("/api/access-requests", json=REQUEST)
    request_id = admin_client.get("/api/access-requests").json()[0]["id"]
    code = admin_client.post(
        f"/api/access-requests/{request_id}/approve"
    ).json()["invite_code"]

    to_them = [m for m in sent if m.to == REQUEST["email"]]
    assert len(to_them) == 1
    assert code in to_them[0].body, "the invite code must be in the email"


# ---------- telling the reviewers ----------

@pytest.fixture
def outbox(monkeypatch):
    """Catch what would have been emailed."""
    sent = []
    monkeypatch.setattr(
        "app.services.access_requests.deliver",
        lambda message: (sent.append(message), True)[1],
    )
    return sent


def test_a_new_request_emails_every_admin(anon_client, monkeypatch, outbox):
    from app.core.config import settings

    monkeypatch.setattr(settings, "admin_emails", "boss@x.example, second@x.example")

    anon_client.post("/api/access-requests", json=REQUEST)

    assert sorted(m.to for m in outbox) == ["boss@x.example", "second@x.example"]
    assert "Harbour Freight Ltd" in outbox[0].subject
    assert REQUEST["email"] in outbox[0].body
    assert REQUEST["note"] in outbox[0].body
    assert "/access-requests" in outbox[0].body, "the reviewer needs the link"


def test_correcting_a_request_does_not_ring_the_bell_again(
    anon_client, monkeypatch, outbox
):
    """A queue that cries wolf stops being read."""
    from app.core.config import settings

    monkeypatch.setattr(settings, "admin_emails", "boss@x.example")

    anon_client.post("/api/access-requests", json=REQUEST)
    anon_client.post(
        "/api/access-requests", json={**REQUEST, "organisation_name": "Harbour Ltd"}
    )

    assert len(outbox) == 1


def test_no_admins_means_no_email_and_no_error(anon_client, monkeypatch, outbox):
    from app.core.config import settings

    monkeypatch.setattr(settings, "admin_emails", "")

    assert anon_client.post("/api/access-requests", json=REQUEST).status_code == 202
    assert outbox == []


def test_a_dead_mail_provider_cannot_lose_the_request(
    anon_client, monkeypatch, session
):
    """The email is a convenience. The row is the record."""
    from app.core.config import settings
    from app.services.email import EmailError

    monkeypatch.setattr(settings, "admin_emails", "boss@x.example")
    monkeypatch.setattr(
        "app.services.access_requests.deliver",
        lambda message: (_ for _ in ()).throw(EmailError("provider down")),
    )

    response = anon_client.post("/api/access-requests", json=REQUEST)

    assert response.status_code == 202, "the person asking must not see a failure"
    assert session.scalar(select(AccessRequestRecord)) is not None
