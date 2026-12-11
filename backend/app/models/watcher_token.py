from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class WatcherTokenRecord(Base):
    """What lets the recording watcher send a transcript in, without a password.

    The watcher runs unattended on somebody's computer, starting when they log
    in. It cannot be asked for a password, and storing one there would hand
    over the whole account to anyone who read the file. A signed-in session
    does not work either: it expires after a fortnight, and it would expire
    quietly, so recordings would simply stop arriving and nobody would know
    why until an invoice went unchecked.

    So the watcher gets a credential of its own, which can do exactly one
    thing — hand in a transcript — and can be taken away on its own without
    touching the person's sign-in. Only a hash is kept here: a copy of this
    table does not let anybody send anything.
    """

    __tablename__ = "watcher_tokens"

    id: Mapped[int] = mapped_column(primary_key=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("organisations.id"), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)

    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)

    # Which computer this one is for, so the right one can be taken away.
    label: Mapped[str] = mapped_column(String(100))

    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())

    # When a transcript last came in on it. A watcher that has stopped
    # working looks exactly like a quiet month of meetings, and this is the
    # only thing that tells them apart.
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    revoked_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
