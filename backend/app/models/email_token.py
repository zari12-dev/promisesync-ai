"""One-time links sent by email: resetting a password, verifying an address.

Only the SHA-256 of the token is stored, exactly as for session tokens, so a
leaked database cannot be used to take over an account. A token is single use
and short lived, and using one invalidates the rest for that purpose.
"""

from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, String, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base

RESET = "password_reset"
VERIFY = "email_verification"


class EmailTokenRecord(Base):
    """A link that was emailed to someone."""

    __tablename__ = "email_tokens"

    id: Mapped[int] = mapped_column(primary_key=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    # password_reset | email_verification
    purpose: Mapped[str] = mapped_column(String(30), index=True)

    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    user: Mapped["UserRecord"] = relationship()
