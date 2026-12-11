"""The credential a recording watcher uses, which cannot be a password.

The watcher runs unattended on somebody's desktop machine, so its credential
sits in a file there. Two things follow, and both are tested here: it must
keep working without anybody tending it, and it must be worth almost nothing
to whoever reads that file.
"""

import pytest
from sqlalchemy import select

from app.core.security import hash_token
from app.models.watcher_token import WatcherTokenRecord
from app.services import watcher_tokens
from app.services.auth import create_organisation, create_user

VTT = (
    b"WEBVTT\n"
    b"NOTE zoom call, 2026-12-10 14:30. Buyer: Ana Reyes. Supplier: Acme.\n\n"
    b"00:00:03.000 --> 00:00:06.000\n"
    b"Tom Hale (Acme): On PO 104 we'll give you a 10% discount.\n\n"
    b"00:00:12.000 --> 00:00:14.000\n"
    b"Ana Reyes: Okay, agreed.\n"
)


@pytest.fixture
def person(session):
    organisation = create_organisation(session, "Watcher Test Org")
    user = create_user(
        session, org_id=organisation.id, email="watch@test.com",
        password="Str0ng-Passw0rd-x9", full_name="Ana Reyes",
    )
    session.commit()
    return user


# ---------- what the credential is worth on its own ----------

def test_only_the_hash_is_kept(session, person):
    """A copy of this table must not let anybody send anything in."""
    _, token = watcher_tokens.issue(session, person, "Reception laptop")
    session.commit()

    stored = session.execute(select(WatcherTokenRecord)).scalar_one()

    assert token not in str(stored.__dict__)
    assert stored.token_hash == hash_token(token)


def test_each_computer_gets_its_own(session, person):
    """So that one machine can be switched off without touching the others."""
    _, first = watcher_tokens.issue(session, person, "Laptop")
    _, second = watcher_tokens.issue(session, person, "Desk PC")

    assert first != second


def test_a_credential_is_recognisable_on_sight(session, person):
    """It will turn up in a config file and a support ticket. Somebody has to
    be able to tell what it is, and search for it, in order to revoke it."""
    _, token = watcher_tokens.issue(session, person)

    assert token.startswith("psw_")


# ---------- who it lets in ----------

def test_a_live_credential_names_its_owner(session, person):
    _, token = watcher_tokens.issue(session, person)
    session.commit()

    assert watcher_tokens.user_for_token(session, token).id == person.id


@pytest.mark.parametrize(
    "offered", ["", None, "psw_nonsense", "not-even-close", "Bearer psw_x"]
)
def test_anything_else_lets_nobody_in(session, person, offered):
    watcher_tokens.issue(session, person)
    session.commit()

    assert watcher_tokens.user_for_token(session, offered) is None


def test_a_switched_off_computer_cannot_send_any_more(session, person):
    """The reason to have these at all: a machine somebody lost can be cut
    off without changing the person's own password."""
    record, token = watcher_tokens.issue(session, person)
    session.commit()

    assert watcher_tokens.revoke(session, person.org_id, record.id) is True
    session.commit()

    assert watcher_tokens.user_for_token(session, token) is None


def test_switching_off_twice_is_not_pretended_to_work(session, person):
    record, _ = watcher_tokens.issue(session, person)
    session.commit()
    watcher_tokens.revoke(session, person.org_id, record.id)

    assert watcher_tokens.revoke(session, person.org_id, record.id) is False


def test_another_company_cannot_switch_off_this_one(session, person):
    """An id guessed from somewhere else must not reach into another company."""
    record, token = watcher_tokens.issue(session, person)
    other = create_organisation(session, "Somebody Else")
    session.commit()

    assert watcher_tokens.revoke(session, other.id, record.id) is False
    assert watcher_tokens.user_for_token(session, token) is not None


def test_a_credential_does_not_expire_on_a_timer(session, person):
    """Deliberate. An expiring one would stop recordings arriving without
    saying so, and the first sign would be an invoice nobody could check."""
    record, _ = watcher_tokens.issue(session, person)

    assert record.revoked_at is None
    assert not hasattr(record, "expires_at")


# ---------- knowing whether it still works ----------

def test_sending_something_in_is_recorded(session, person):
    """A watcher that died looks exactly like a quiet month of meetings."""
    _, token = watcher_tokens.issue(session, person)
    session.commit()

    watcher_tokens.user_for_token(session, token)
    session.commit()

    assert session.execute(select(WatcherTokenRecord)).scalar_one().last_used_at


def test_a_computer_is_named_so_the_right_one_can_be_stopped(session, person):
    record, _ = watcher_tokens.issue(session, person, "  Reception   laptop  ")

    assert record.label == "Reception laptop"


def test_an_unnamed_computer_still_gets_a_name(session, person):
    record, _ = watcher_tokens.issue(session, person, "")

    assert record.label == "This computer"


def test_a_very_long_name_is_cut_not_refused(session, person):
    """Set-up must not fail over a pasted machine name."""
    record, _ = watcher_tokens.issue(session, person, "x" * 400)

    assert len(record.label) == 100


def test_every_computer_set_up_here_can_be_seen(session, person):
    watcher_tokens.issue(session, person, "Laptop")
    watcher_tokens.issue(session, person, "Desk PC")
    session.commit()

    assert [w.label for w in watcher_tokens.for_org(session, person.org_id)] == [
        "Desk PC", "Laptop",
    ]


def test_another_companys_computers_are_not_listed(session, person):
    watcher_tokens.issue(session, person, "Laptop")
    other = create_organisation(session, "Somebody Else")
    session.commit()

    assert watcher_tokens.for_org(session, other.id) == []


# ---------- the door it opens, and the doors it does not ----------

def test_a_watcher_can_hand_a_transcript_in(client):
    """The whole purpose. No password, no session, no browser."""
    token = client.post("/api/watchers", json={"label": "Desk PC"}).json()["token"]
    bare = client
    bare.cookies.clear()

    response = bare.post(
        "/api/uploads",
        files=[("files", ("meeting-2026-12-10-PO-104.vtt", VTT, "text/vtt"))],
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 200, response.text
    report = response.json()["reports"][0]
    assert report["ok"], report


def test_a_watchers_credential_cannot_read_the_invoices(client):
    """This is why it is safe to leave in a file on somebody's desktop. If it
    opened the rest of the application, a copied file would hand over every
    invoice, decision and supplier the company has."""
    token = client.post("/api/watchers", json={"label": "Desk PC"}).json()["token"]
    client.cookies.clear()
    headers = {"Authorization": f"Bearer {token}"}

    for path in ("/api/invoices", "/api/purchase-orders", "/api/watchers", "/api/audit"):
        assert client.get(path, headers=headers).status_code == 401, path


def test_handing_something_in_with_nothing_at_all_is_refused(client):
    client.cookies.clear()

    response = client.post(
        "/api/uploads",
        files=[("files", ("meeting-2026-12-10-PO-104.vtt", VTT, "text/vtt"))],
    )

    assert response.status_code == 401


def test_a_switched_off_watcher_is_refused_at_the_door(client):
    made = client.post("/api/watchers", json={"label": "Lost laptop"}).json()
    client.delete(f"/api/watchers/{made['watcher']['id']}")
    client.cookies.clear()

    response = client.post(
        "/api/uploads",
        files=[("files", ("meeting-2026-12-10-PO-104.vtt", VTT, "text/vtt"))],
        headers={"Authorization": f"Bearer {made['token']}"},
    )

    assert response.status_code == 401


# ---------- setting one up from the application ----------

def test_setting_one_up_shows_the_credential_once(client):
    response = client.post("/api/watchers", json={"label": "Desk PC"})

    assert response.status_code == 201
    body = response.json()
    assert body["token"].startswith("psw_")
    assert body["buyer"], "the watcher needs to know whose side it is on"


def test_the_credential_is_never_shown_again(client):
    client.post("/api/watchers", json={"label": "Desk PC"})

    listed = client.get("/api/watchers").json()

    assert listed, "the computer should still be listed"
    assert "token" not in listed[0]
    assert all("psw_" not in str(v) for v in listed[0].values())


def test_switching_off_something_that_is_not_there_says_so(client):
    assert client.delete("/api/watchers/4040").status_code == 404


def test_signing_in_is_needed_to_set_one_up(anon_client):
    assert anon_client.post("/api/watchers", json={"label": "x"}).status_code == 401
    assert anon_client.get("/api/watchers").status_code == 401


# ---------- a JSON body that does not say it is JSON ----------
#
# fetch sends a string body as "text/plain;charset=UTF-8" unless told
# otherwise, and the API then refuses to read it — answering 422 with a
# complaint about data that is perfectly valid. Two buttons shipped broken
# this way. The guard belongs here because it is the API's behaviour that
# makes the mistake invisible: the message blames the data, not the header.

def test_a_body_sent_as_plain_text_is_refused_not_misread(client):
    """If this ever starts succeeding, the API has got lax and the real
    protection — the client always saying what it sends — is untested."""
    response = client.post(
        "/api/watchers",
        content=b'{"label":"Desk PC"}',
        headers={"Content-Type": "text/plain;charset=UTF-8"},
    )

    assert response.status_code == 422


def test_a_body_that_says_it_is_json_is_read(client):
    response = client.post(
        "/api/watchers",
        content=b'{"label":"Desk PC"}',
        headers={"Content-Type": "application/json"},
    )

    assert response.status_code == 201, response.text
    assert response.json()["watcher"]["label"] == "Desk PC"
