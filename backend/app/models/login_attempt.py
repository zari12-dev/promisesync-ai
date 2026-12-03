"""Failed sign-in attempts, so guessing a password can be slowed down.

Kept in the database rather than in memory on purpose: an in-memory counter is
reset by every restart and is not shared between worker processes, so it would
not actually stop anyone.

There is no `org_id` here. An attempt is recorded before anyone is identified —
the email may not belong to an account at all — so it cannot belong to an
organisation.
"""

from datetime import datetime

from sqlalchemy import Boolean, DateTime, Index, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class LoginAttemptRecord(Base):
    """One sign-in attempt, successful or not."""

    __tablename__ = "login_attempts"
    __table_args__ = (
        # The two lookups the rate limiter makes on every attempt
        Index("ix_login_attempts_email_time", "email", "created_at"),
        Index("ix_login_attempts_ip_time", "ip_address", "created_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(320))
    ip_address: Mapped[str] = mapped_column(String(64))
    successful: Mapped[bool] = mapped_column(Boolean)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
