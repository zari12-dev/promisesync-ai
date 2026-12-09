"""The organisation every piece of data belongs to.

One organisation is one customer's workspace. Purchase orders, invoices, deals,
decisions and audit lines all carry `org_id`, and every query filters on it, so
one customer can never read another's books.
"""

from datetime import datetime

from sqlalchemy import DateTime, String, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base


class OrganisationRecord(Base):
    """A workspace. Colleagues share one; customers never do."""

    __tablename__ = "organisations"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    # Shared with a colleague so they can join this organisation at signup
    invite_code: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    # An organisation is retired by closing it, never by deleting it: its audit
    # trail has to survive, and the trail is what the product is for.
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # The name, not a foreign key: a link back to users would make a cycle
    # between the two tables, which breaks table ordering and join inference
    closed_by: Mapped[str | None] = mapped_column(String(200))

    @property
    def is_closed(self) -> bool:
        return self.closed_at is not None

    users: Mapped[list["UserRecord"]] = relationship(back_populates="organisation")
