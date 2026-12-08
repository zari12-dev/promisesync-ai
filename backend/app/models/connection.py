"""A link between one organisation and one ERP system.

Tokens are stored encrypted (app/core/crypto.py), never as they arrive from the
provider: a refresh token is a long-lived key to a customer's accounting system.
"""

from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, String, Text, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base


class ConnectionRecord(Base):
    """One organisation's connection to one provider, e.g. QuickBooks."""

    __tablename__ = "connections"
    __table_args__ = (
        # An organisation links each provider once
        UniqueConstraint("org_id", "provider", name="uq_connection_org_provider"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("organisations.id"), index=True)
    provider: Mapped[str] = mapped_column(String(30), index=True)

    # connected | disconnected | error
    status: Mapped[str] = mapped_column(String(20), default="disconnected")

    # The provider's own id for the company, e.g. the QuickBooks realm id
    external_id: Mapped[str | None] = mapped_column(String(100))
    external_name: Mapped[str | None] = mapped_column(String(200))

    # Set only for providers where the customer registers the integration in
    # their own system, so the credentials belong to them and not to us.
    # Stored encrypted, like the tokens.
    client_id: Mapped[str | None] = mapped_column(Text)
    client_secret: Mapped[str | None] = mapped_column(Text)

    access_token: Mapped[str | None] = mapped_column(Text)
    refresh_token: Mapped[str | None] = mapped_column(Text)
    access_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    connected_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    connected_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_sync_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_sync_error: Mapped[str | None] = mapped_column(Text)
    purchase_orders_synced: Mapped[int] = mapped_column(default=0)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    connected_by: Mapped["UserRecord | None"] = relationship()


class OAuthStateRecord(Base):
    """One in-flight authorisation handshake.

    The `state` value goes out to the provider and comes back on the redirect.
    It is what ties the callback to an organisation, so it is random, single use
    and short lived — the callback arrives from the provider, not from a page of
    ours, so nothing else in that request can be trusted to say who it is for.
    """

    __tablename__ = "oauth_states"

    id: Mapped[int] = mapped_column(primary_key=True)
    state: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("organisations.id"), index=True)
    provider: Mapped[str] = mapped_column(String(30))
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    # Providers whose URLs contain the customer's own account, e.g. NetSuite
    account_id: Mapped[str | None] = mapped_column(String(100))
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
