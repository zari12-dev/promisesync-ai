from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """All app settings. Values come from .env, defaults are used if missing."""

    app_name: str = "PromiseSync AI"
    environment: str = "development"
    frontend_origin: str = "http://localhost:3000"
    # 4, not 10, because the app is deployed on a serverless host that refuses
    # any request body over 4.5 MB before our code ever runs — the caller would
    # get a bare "413 payload too large" with nobody left to explain it. Raise
    # it when self-hosting, where no such ceiling exists.
    max_upload_mb: int = 4

    # Whether anyone reaching the API may start a new organisation. True is right
    # for local development; set ALLOW_OPEN_SIGNUP=false anywhere reachable, and
    # people join by invite code instead.
    allow_open_signup: bool = True

    # Who may read and decide access requests, comma separated. There is no
    # role system: this is the whole of it, and it is deliberately a setting
    # rather than a database flag so it cannot be granted from inside the app.
    admin_emails: str = ""

    # ---- how suppliers write slash dates ----
    # 12/09/2026 is the ninth of December to most of the world and the
    # twelfth of September in the United States, and a parser cannot tell
    # which from the digits. Guessing wrong moves a due date by three
    # months, so the default refuses an ambiguous slash date rather than
    # pick one: such an invoice is kept and sent to a person.
    #
    # Set this when you know what your suppliers print:
    #   "strict"       refuse the ambiguous ones (the default)
    #   "month_first"  12/09/2026 is 9 December  (QuickBooks, US templates)
    #   "day_first"    12/09/2026 is 12 September (UK, EU, PK templates)
    invoice_date_order: str = "strict"

    # ---- reading transcripts with a language model ----
    # "none" keeps the rule-based extractor alone, which is what ships. The
    # model only ever proposes: every proposal is checked against the
    # transcript and then goes through the same matching rules.
    ai_backend: str = "none"
    gemini_api_key: str = ""
    gemini_model: str = "gemini-3.8-flash"
    anthropic_api_key: str = ""
    anthropic_model: str = "claude-opus-5-5"

    # Deliberately below rules.matching.MIN_CONFIDENCE, so a deal a model
    # found always reaches a person. See app/extraction/ai.py.
    ai_confidence_ceiling: float = 0.89

    # How the session cookie is scoped. Left empty it is worked out from the
    # environment, which is almost always what you want — see session_samesite.
    cookie_samesite: str = ""

    # Email. "console" writes messages to the log and sends nothing, which is
    # the right default: password reset works on a laptop with no signup, and
    # the link to click appears in the output. "smtp" or "resend" to send.
    email_backend: str = "console"
    email_from: str = "PromiseSync AI <noreply@promisesync.local>"

    smtp_host: str = ""
    smtp_port: int = 587
    smtp_username: str = ""
    smtp_password: str = ""
    smtp_use_ssl: bool = False

    resend_api_key: str = ""
    database_url: str = ""

    # Encrypts the ERP tokens stored in the connections table.
    # Generate one with:  python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
    encryption_key: str = ""

    # QuickBooks Online. Values come from an app created at developer.intuit.com.
    quickbooks_client_id: str = ""
    quickbooks_client_secret: str = ""
    quickbooks_redirect_uri: str = "http://localhost:8000/api/connectors/quickbooks/callback"
    quickbooks_environment: str = "sandbox"  # sandbox or production

    # NetSuite. Values come from an Integration record inside a NetSuite account.
    netsuite_client_id: str = ""
    netsuite_client_secret: str = ""
    netsuite_redirect_uri: str = "http://localhost:8000/api/connectors/netsuite/callback"

    # Zoom. From an app created at marketplace.zoom.us
    zoom_client_id: str = ""
    zoom_client_secret: str = ""
    zoom_redirect_uri: str = "http://localhost:8000/api/connectors/zoom/callback"

    # Google Meet. From an OAuth client in a Google Cloud project
    google_client_id: str = ""
    google_client_secret: str = ""
    google_redirect_uri: str = "http://localhost:8000/api/connectors/google_meet/callback"

    # Microsoft Teams. From an Azure app registration, with admin consent
    teams_client_id: str = ""
    teams_client_secret: str = ""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    @property
    def sqlalchemy_url(self) -> str:
        """The database URL with an explicit driver.

        A plain "postgresql://" URL makes SQLAlchemy reach for psycopg2, which
        this project does not install. We ship psycopg (v3), so name it.
        """
        url = self.database_url.strip()
        if url.startswith("postgresql://"):
            return "postgresql+psycopg://" + url[len("postgresql://") :]
        if url.startswith("postgres://"):
            return "postgresql+psycopg://" + url[len("postgres://") :]
        return url

    @property
    def is_development(self) -> bool:
        return self.environment.strip().lower() == "development"

    @property
    def session_samesite(self) -> str:
        """SameSite for the session cookie.

        Locally the app and the API are both on localhost, so they are the same
        site and "lax" is right. Deployed they are not: the frontend sits on one
        host and the API on another, and a Lax cookie is simply not sent on a
        cross-site request — everyone would appear signed out with no error
        anywhere. "none" is required there, and the browser only accepts it on a
        secure cookie, which is why the two are decided together.
        """
        if self.cookie_samesite.strip():
            return self.cookie_samesite.strip().lower()
        return "lax" if self.is_development else "none"

    @property
    def session_cookie_secure(self) -> bool:
        """HTTPS-only outside development, and always when SameSite is none."""
        return not self.is_development or self.session_samesite == "none"

    @property
    def admin_email_set(self) -> set[str]:
        """Lower-cased admin addresses."""
        return {e.strip().lower() for e in self.admin_emails.split(",") if e.strip()}

    @property
    def allowed_origins(self) -> list[str]:
        """Browser origins allowed to call the API."""
        origins = [o.strip() for o in self.frontend_origin.split(",")]
        return [o for o in origins if o]

    @property
    def quickbooks_configured(self) -> bool:
        """Whether an Intuit app has been set up in .env."""
        return bool(self.quickbooks_client_id and self.quickbooks_client_secret)

    @property
    def netsuite_configured(self) -> bool:
        """Whether a NetSuite integration record has been set up in .env."""
        return bool(self.netsuite_client_id and self.netsuite_client_secret)

    @property
    def zoom_configured(self) -> bool:
        return bool(self.zoom_client_id and self.zoom_client_secret)

    @property
    def google_configured(self) -> bool:
        return bool(self.google_client_id and self.google_client_secret)

    @property
    def teams_configured(self) -> bool:
        return bool(self.teams_client_id and self.teams_client_secret)

    @property
    def max_upload_bytes(self) -> int:
        """The upload size limit in bytes."""
        return self.max_upload_mb * 1024 * 1024


settings = Settings()
