
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """All app settings. Values come from .env, defaults are used if missing."""

    app_name: str = "PromiseSync AI"
    environment: str = "development"
    frontend_origin: str = "http://localhost:3000"
    max_upload_mb: int = 10
    class Settings(BaseSettings):
        """All app settings. Values come from .env, defaults are used if missing."""

    app_name: str = "PromiseSync AI"
    environment: str = "development"
    frontend_origin: str = "http://localhost:3000"
    max_upload_mb: int = 10
    database_url: str = ""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


settings = Settings()
