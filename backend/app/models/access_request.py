"""A company asking to be let in.

With open signup switched off, an invite code is the only way in — which works
for a colleague joining an existing organisation and not at all for a company
that has never heard of us. This is the front door for those: they ask, and
somebody decides.

It is deliberately not an account. Nothing is created until a request is
approved, so a stranger filling this in gains no access to anything.
"""

from datetime import datetime

from sqlalchemy import DateTime, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base

PENDING = "pending"
APPROVED = "approved"
DECLINED = "declined"


class AccessRequestRecord(Base):
    """Somebody asking for access, and what was decided."""

    __tablename__ = "access_requests"

    id: Mapped[int] = mapped_column(primary_key=True)

    full_name: Mapped[str] = mapped_column(String(200))
    organisation_name: Mapped[str] = mapped_column(String(200))
    email: Mapped[str] = mapped_column(String(320), index=True)
    note: Mapped[str | None] = mapped_column(Text)

    # pending | approved | declined
    status: Mapped[str] = mapped_column(String(20), default=PENDING, index=True)

    # Kept to stop one person filing the same request a thousand times. Same
    # reason login attempts keep one, and treated with the same care.
    ip_address: Mapped[str | None] = mapped_column(String(64), index=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    decided_by: Mapped[str | None] = mapped_column(String(200))
    decision_note: Mapped[str | None] = mapped_column(Text)

    # Filled in on approval: the organisation created for them, and the code
    # they use to sign up. Kept so the code can be read again if the email
    # never arrived.
    org_id: Mapped[int | None] = mapped_column(Integer)
    invite_code: Mapped[str | None] = mapped_column(String(32))

    @property
    def is_pending(self) -> bool:
        return self.status == PENDING
