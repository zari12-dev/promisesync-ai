from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """All app settings. Values come from .env, defaults are used if missing."""

    app_name: str = "PromiseSync AI"
    environment: str = "development"
    frontend_origin: str = "http://localhost:3000"
    max_upload_mb: int = 10
    database_url: str = ""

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
    def max_upload_bytes(self) -> int:
        """The upload size limit in bytes."""
        return self.max_upload_mb * 1024 * 1024


settings = Settings()
