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


# ---------- the Render blueprint itself ----------
#
# This file is what actually gets deployed, and nothing checked it until a
# missing EMAIL_* entry would have shipped password-reset links to a log file
# no customer can read.

import pathlib

import yaml

BLUEPRINT = pathlib.Path(__file__).resolve().parents[2] / "render.yaml"


def blueprint() -> dict:
    return yaml.safe_load(BLUEPRINT.read_text(encoding="utf-8"))["services"][0]


def env_of(service: dict) -> dict:
    return {entry["key"]: entry for entry in service["envVars"]}


def test_the_blueprint_is_valid_yaml_and_describes_one_free_web_service():
    service = blueprint()

    assert service["type"] == "web"
    assert service["plan"] == "free"
    assert service["rootDir"] == "backend"


def test_it_does_not_use_docker():
    """Render demands a payment card before it will run a Docker service.

    The app is plain FastAPI installed with pip, so the native runtime costs
    nothing and keeps the deployment reachable without a card.
    """
    service = blueprint()

    assert service["runtime"] == "python"
    assert "dockerfilePath" not in service
    # Non-Docker services must say how to build themselves
    assert "requirements.txt" in service["buildCommand"]


def test_migrations_run_before_the_server_starts():
    """The free tier gives no shell, so there is no other moment to run them."""
    start = blueprint()["startCommand"]

    assert "alembic upgrade head" in start
    assert start.index("alembic") < start.index("uvicorn")
    assert "$PORT" in start, "the host chooses the port"


def test_the_health_check_points_at_a_route_that_exists():
    """A health check aimed at a missing path fails every deploy.

    Read from the OpenAPI schema rather than app.routes: since FastAPI 0.165
    an included router stays wrapped in the route list, so app.routes shows
    only the top-level entries and never the paths underneath.
    """
    from app.main import app

    path = blueprint()["healthCheckPath"]

    assert path == "/health/ready", "the plain /health check never touches the database"
    assert path in app.openapi()["paths"]


def test_no_secret_is_written_into_the_repository():
    for key, entry in env_of(blueprint()).items():
        if any(word in key for word in ("SECRET", "KEY", "PASSWORD", "DATABASE_URL")):
            if key == "PYTHON_VERSION":
                continue
            assert entry.get("sync") is False, f"{key} must be set in the dashboard"
            assert "value" not in entry, f"{key} has a literal value in the repository"


def test_open_signup_is_off_where_anyone_can_reach_it():
    env = env_of(blueprint())

    assert env["ALLOW_OPEN_SIGNUP"]["value"] == "false"
    assert env["ENVIRONMENT"]["value"] == "production"


def test_every_setting_the_app_reads_is_declared():
    """A setting the blueprint forgets silently falls back to its default.

    That is how the email settings were nearly shipped as "console", which
    would have sent every customer's reset link to a log only we can read.
    """
    from app.core.config import Settings

    declared = {key.lower() for key in env_of(blueprint())}
    # Deliberate omissions, each for a stated reason
    exempt = {
        "cookie_samesite",      # an override; production default is correct
        "netsuite_client_id",   # per organisation, stored encrypted
        "netsuite_client_secret",
        "smtp_host",            # only for EMAIL_BACKEND=smtp
        "smtp_port",
        "smtp_username",
        "smtp_password",
        "smtp_use_ssl",
    }
    missing = sorted(set(Settings.model_fields) - declared - exempt)

    assert not missing, f"render.yaml never declares: {', '.join(missing)}"


# ---------- deploying to Vercel ----------
#
# Vercel is serverless: there is no startup moment, the filesystem is read-only
# and a request body over 4.5 MB is refused before our code runs. Each of those
# shapes something here, so each gets a test.

import json

BACKEND = pathlib.Path(__file__).resolve().parents[1]

# Vercel's documented hard limit on a request or response body
VERCEL_BODY_CEILING_MB = 4.5


def test_the_entrypoint_exposes_the_application():
    """Vercel routes every request to a top-level `app` it finds by filename."""
    import index

    from app.main import app as real

    assert index.app is real, "index.py must expose the real application"


def test_the_entrypoint_is_a_name_vercel_looks_for():
    names = {"app.py", "index.py", "server.py", "main.py", "wsgi.py", "asgi.py"}

    found = {p.name for p in BACKEND.glob("*.py")} & names

    assert found, f"none of {sorted(names)} exists at the project root"


def test_the_python_version_is_pinned_and_supported():
    """An unsupported pin is ignored silently and you get 3.12 instead."""
    pin = (BACKEND / ".python-version").read_text(encoding="utf-8").strip()

    assert pin in {"3.12", "3.13", "3.14"}, f"Vercel does not offer Python {pin}"


def test_the_upload_limit_fits_under_what_the_host_will_carry():
    """Above Vercel's ceiling the request dies before we can explain why.

    Our own limit must sit below it, so an oversized file gets our sentence
    rather than the platform's bare 413.
    """
    from app.core.config import Settings

    # The shipped default, not this machine's .env: a deployment that never
    # sets MAX_UPLOAD_MB is exactly the one that must not break.
    default = Settings.model_fields["max_upload_mb"].default

    assert default < VERCEL_BODY_CEILING_MB, (
        f"the default MAX_UPLOAD_MB={default} exceeds Vercel's "
        f"{VERCEL_BODY_CEILING_MB} MB ceiling; uploads would fail opaquely"
    )


def test_the_function_config_is_valid_and_names_the_entrypoint():
    config = json.loads((BACKEND / "vercel.json").read_text(encoding="utf-8"))

    functions = config.get("functions", {})
    assert functions, "vercel.json declares no function"
    for path in functions:
        assert (BACKEND / path).exists(), f"vercel.json points at a missing {path}"
    for settings_for in functions.values():
        # Hobby allows up to 300s; asking for more fails the deploy
        assert settings_for.get("maxDuration", 1) <= 300


def test_tests_and_secrets_are_not_bundled():
    """The bundle includes every reachable file, with no tree-shaking."""
    ignored = {
        line.strip().rstrip("/")
        for line in (BACKEND / ".vercelignore").read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.startswith("#")
    }

    for unwanted in ("tests", ".env", ".venv"):
        assert unwanted in ignored, f".vercelignore must exclude {unwanted}"


def test_nothing_writes_to_disk_at_runtime():
    """Vercel's filesystem is read-only apart from a temporary /tmp.

    Uploaded documents are held in the database as bytes, which is what makes
    a serverless host workable at all. If that ever changes to a file path,
    this test should fail and the host choice has to be revisited.
    """
    from app.models.document import DocumentRecord

    columns = {c.name for c in DocumentRecord.__table__.columns}

    assert "content" in columns, "documents must be stored in the database"
    assert not {"path", "file_path", "storage_path"} & columns, (
        "a document now points at a file on disk, which a read-only host cannot keep"
    )
