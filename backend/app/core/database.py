"""Database connection. The only place that knows how to reach Postgres."""

from collections.abc import Iterator

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.core.config import settings


class Base(DeclarativeBase):
    """Every database table (model) inherits from this."""


_engine: Engine | None = None

SessionLocal = sessionmaker(autoflush=False, expire_on_commit=False)


def get_engine() -> Engine:
    """The one engine for this process, built the first time it is asked for.

    Built lazily so that importing this module never fails. Tests and tools
    that do not touch the database can import the app without a live DATABASE_URL.
    """
    global _engine
    if _engine is None:
        url = settings.sqlalchemy_url
        if not url:
            raise RuntimeError(
                "DATABASE_URL is not set. Copy backend/.env.example to "
                "backend/.env and fill it in."
            )
        _engine = create_engine(url, pool_pre_ping=True, future=True)
    return _engine


def get_session() -> Iterator[Session]:
    """One session per request: opened, used, always closed."""
    session = SessionLocal(bind=get_engine())
    try:
        yield session
    finally:
        session.close()
