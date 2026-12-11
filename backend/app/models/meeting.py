from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, String, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class MeetingRecord(Base):
    """A call booked against the order it is about.

    **Why a booked meeting matters more than it looks.** On a free plan the
    recording never leaves the host's computer, so the only way the rest of
    this system can tell which order a recording belongs to is the name of
    the folder the platform wrote it into — and that name comes from the
    meeting's topic. A meeting started by hand is called "Ana's Zoom Meeting"
    and names no order, so its recording is left alone rather than guessed
    at. Booking it here is what puts the order number in the folder name, and
    therefore what lets a promise made on a call ever reach an invoice.

    `auto_recording` is what the platform *agreed* to, not what was asked
    for. A free account cannot record to the cloud and quietly downgrades the
    request, so the answer has to be stored and shown rather than assumed.
    """

    __tablename__ = "meetings"
    __table_args__ = (
        UniqueConstraint("org_id", "provider", "meeting_id", name="uq_meeting_org_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("organisations.id"), index=True)
    po_number: Mapped[str] = mapped_column(String(50), index=True)

    provider: Mapped[str] = mapped_column(String(30))
    meeting_id: Mapped[str] = mapped_column(String(80), index=True)
    topic: Mapped[str] = mapped_column(String(300))

    # What the manager sends the supplier. Anyone holding it can join, which
    # is the point: the supplier has no account here and never needs one.
    join_url: Mapped[str] = mapped_column(String(600))

    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    minutes: Mapped[int] = mapped_column(Integer)
    auto_recording: Mapped[str] = mapped_column(String(20))

    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
