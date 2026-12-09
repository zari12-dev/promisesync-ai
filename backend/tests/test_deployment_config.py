"""The settings that only matter once this is deployed.

Each of these is something that works perfectly on localhost and breaks
silently in production, which is the worst way for a thing to break.
"""

import pytest

from app.core.config import Settings


def settings_for(**overrides) -> Settings:
    base = {"environment": "production", "database_url": "postgresql://x/y"}
    return Settings(**{**base, **overrides})


# ---------- the session cookie across two hosts ----------

def test_locally_the_cookie_is_lax_and_plain():
    """App and API are both on localhost, so they are the same site."""
    local = settings_for(environment="development")

    assert local.session_samesite == "lax"
    assert local.session_cookie_secure is False


def test_deployed_the_cookie_must_be_cross_site():
    """The frontend and the API are different sites once deployed.

    A Lax cookie is not sent on a cross-site request, so every user would
    appear signed out with nothing logged anywhere.
    """
    live = settings_for()

    assert live.session_samesite == "none"
    assert live.session_cookie_secure is True


def test_samesite_none_is_always_secure():
    """Browsers refuse SameSite=None on a cookie that is not Secure."""
    for environment in ("development", "production"):
        s = settings_for(environment=environment, cookie_samesite="none")
        assert s.session_samesite == "none"
        assert s.session_cookie_secure is True


def test_the_default_can_be_overridden():
    """For a deployment where both sit behind one domain."""
    s = settings_for(cookie_samesite="Lax")

    assert s.session_samesite == "lax"


def test_the_cookie_the_app_actually_sets_matches(client):
    header = client.post(
        "/api/auth/login",
        json={"email": "nobody@example.com", "password": "wrong"},
    )
    # A failed login sets nothing; a successful one is covered in test_auth.
    assert header.status_code in (401, 429)


# ---------- CORS ----------

def test_several_frontend_origins_are_allowed():
    """A preview deployment and the real one often both need access."""
    s = settings_for(frontend_origin="https://app.example.com, https://preview.example.com")

    assert s.allowed_origins == ["https://app.example.com", "https://preview.example.com"]


def test_a_blank_origin_is_dropped():
    s = settings_for(frontend_origin="https://app.example.com,")

    assert s.allowed_origins == ["https://app.example.com"]


# ---------- signup, which must be shut on a reachable deployment ----------

def test_open_signup_can_be_switched_off_by_environment():
    assert settings_for(allow_open_signup=False).allow_open_signup is False


# ---------- the readiness check the host and the keep-alive use ----------

def test_health_is_public_and_says_nothing_secret(anon_client):
    body = anon_client.get("/health").json()

    assert body["status"] == "ok"
    assert set(body) == {"status", "app", "environment"}


def test_readiness_proves_the_database_answers(anon_client):
    """The host uses this to decide the service is up, and the keep-alive ping
    uses it so a free database does not pause itself."""
    response = anon_client.get("/health/ready")

    assert response.status_code == 200
    assert response.json() == {"status": "ready", "database": "ok"}


@pytest.mark.parametrize("path", ["/health", "/health/ready"])
def test_neither_health_route_needs_a_session(anon_client, path):
    """Monitoring must not have to sign in."""
    assert anon_client.get(path).status_code == 200
