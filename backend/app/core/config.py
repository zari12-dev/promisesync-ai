from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """All app settings. Values come from .env, defaults are used if missing."""

    app_name: str = "PromiseSync AI"
    environment: str = "development"
    frontend_origin: str = "http://localhost:3000"
    max_upload_mb: int = 10

    # Whether anyone reaching the API may start a new organisation. True is right
    # for local development; set ALLOW_OPEN_SIGNUP=false anywhere reachable, and
    # people join by invite code instead.
    allow_open_signup: bool = True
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
