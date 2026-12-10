"""Shared fixtures for the tests that touch the database.

Every DB test runs against a fresh in-memory SQLite database, never the real
Postgres in .env: the suite must be runnable offline and must never write to
live data. The models are plain SQLAlchemy, so the same metadata builds on both.
"""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.models  # noqa: F401  (registers every table before create_all)
from app.core import audit_guard
from app.core.config import settings
from app.core.database import Base, get_session
from app.main import app as fastapi_app

FIXTURES = Path(__file__).parent / "fixtures"

# The order a real upload arrives in: orders, calls, then the invoices
ALL_FILES = [
    "po_export_ERP.csv",
    "transcript_teams_PO-104.vtt",
    "transcript_zoom_PO-120.vtt",
    "invoice_INV-2281_PO-104.pdf",
    "invoice_INV-2285_PO-111.pdf",
    "invoice_INV-2294_PO-120.pdf",
]

TEST_USER_NAME = "Test Reviewer"
TEST_USER_EMAIL = "reviewer@example.com"
TEST_USER_PASSWORD = "a-long-enough-password"
TEST_ORG_NAME = "Test Organisation"
TEST_USER = {
    "email": TEST_USER_EMAIL,
    "full_name": TEST_USER_NAME,
    "password": TEST_USER_PASSWORD,
    "organisation_name": TEST_ORG_NAME,
}

# A second, unrelated organisation — used to prove the two cannot see each other
OTHER_USER = {
    "email": "rival@example.com",
    "full_name": "Rival Reviewer",
    "password": "a-different-password",
    "organisation_name": "Rival Traders",
}


def read_fixture(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()


def upload_payload(names: list[str]) -> list[tuple[str, tuple[str, bytes, str]]]:
    """multipart/form-data for the uploads endpoint."""
    return [
        ("files", (name, read_fixture(name), "application/octet-stream")) for name in names
    ]


@pytest.fixture(autouse=True)
def no_ambient_credentials(monkeypatch):
    """Keep the suite away from whatever is in the developer's own .env.

    A test must behave the same on a machine with real credentials configured
    as on one without. Every provider's client id and secret is cleared here,
    found by name rather than listed, so adding a sixth provider cannot
    quietly leave a gap — which is exactly what happened when Zoom and Google
    were added to a list that only cleared QuickBooks and NetSuite.

    The same applies to anything that talks to a third party on its own. When
    a real GEMINI_API_KEY first appeared in a .env, the suite started calling
    Google for real: it went from 46 seconds to 16 minutes and a test failed
    because the ambient backend was no longer `none`. Tests must not spend
    money or depend on a network, so the outbound backends are forced off
    here. A test that wants one sets it itself.
    """
    for name in dir(settings):
        if name.endswith(("_client_id", "_client_secret", "_api_key")):
            monkeypatch.setattr(settings, name, "")

    # A developer who sets INVOICE_DATE_ORDER for their own suppliers must
    # not change what the suite asserts. Tests that need another order say
    # so themselves.
    monkeypatch.setattr(settings, "invoice_date_order", "strict")
    monkeypatch.setattr(settings, "ai_backend", "none")
    monkeypatch.setattr(settings, "email_backend", "console")


@pytest.fixture
def engine():
    """One empty SQLite database per test, held open by a single connection."""
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)

    # The same append-only rule the migration puts on Postgres, so the tests
    # exercise the guarantee rather than assuming it
    with engine.begin() as connection:
        for statement in audit_guard.create_statements("sqlite"):
            connection.exec_driver_sql(statement)

    try:
        yield engine
    finally:
        Base.metadata.drop_all(engine)
        engine.dispose()


@pytest.fixture
def new_session(engine):
    """A factory, so a test can prove a change really reached the database."""
    return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


@pytest.fixture
def session(new_session):
    session = new_session()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture
def org(session):
    """An organisation for tests that call the services directly."""
    from app.services.auth import create_organisation

    organisation = create_organisation(session, "Service Test Org")
    session.commit()
    return organisation


@pytest.fixture
def anon_client(new_session):
    """The real app with only the database swapped out, nobody signed in."""

    def override_get_session():
        session = new_session()
        try:
            yield session
        finally:
            session.close()

    fastapi_app.dependency_overrides[get_session] = override_get_session
    with TestClient(fastapi_app) as test_client:
        yield test_client
    fastapi_app.dependency_overrides.clear()


@pytest.fixture
def client(anon_client):
    """Signed in as the test reviewer.

    Signup sets the session cookie, and TestClient keeps cookies between
    requests, so every later call on this client is authenticated.
    """
    response = anon_client.post("/api/auth/signup", json=TEST_USER)
    assert response.status_code == 201, response.text
    return anon_client


@pytest.fixture
def other_client(new_session):
    """A second browser signed in to a different organisation."""

    def override_get_session():
        session = new_session()
        try:
            yield session
        finally:
            session.close()

    fastapi_app.dependency_overrides[get_session] = override_get_session
    with TestClient(fastapi_app) as test_client:
        response = test_client.post("/api/auth/signup", json=OTHER_USER)
        assert response.status_code == 201, response.text
        yield test_client


@pytest.fixture
def loaded_client(client):
    """Signed in, with all six real files already uploaded."""
    response = client.post("/api/uploads", files=upload_payload(ALL_FILES))
    assert response.status_code == 200, response.text
    return client
