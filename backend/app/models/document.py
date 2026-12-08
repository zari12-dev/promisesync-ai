"""Every file that was uploaded, kept so a decision can be re-examined.

Until now a file was parsed and then thrown away: `invoices.source_file` named
something that no longer existed anywhere. An audit trail that cannot produce
the document it is about is not much of an audit trail.

The bytes live in the database. For invoice PDFs and CSV exports — kilobytes
each, capped by MAX_UPLOAD_MB — that is simpler and more durable than a second
system to configure, and it inherits the backups the database already has. If
documents ever grow past that, this is the one table to move to object storage:
nothing else reads the bytes.
"""

from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, LargeBinary, String, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base


class DocumentRecord(Base):
    """One uploaded file, kept exactly as it arrived."""

    __tablename__ = "documents"
    __table_args__ = (
        # The same bytes are stored once per organisation, however often sent
        UniqueConstraint("org_id", "file_hash", name="uq_document_org_hash"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("organisations.id"), index=True)

    filename: Mapped[str] = mapped_column(String(300))
    # purchase_orders | invoice | transcript | email
    kind: Mapped[str] = mapped_column(String(30), index=True)
    content_type: Mapped[str] = mapped_column(String(100), default="application/octet-stream")
    file_hash: Mapped[str] = mapped_column(String(64), index=True)
    size_bytes: Mapped[int] = mapped_column(Integer)
    content: Mapped[bytes] = mapped_column(LargeBinary)

    # What the file turned into, so the review page can link back to it
    invoice_number: Mapped[str | None] = mapped_column(String(50), index=True)
    po_number: Mapped[str | None] = mapped_column(String(50), index=True)

    uploaded_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    uploaded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    uploaded_by: Mapped["UserRecord | None"] = relationship()
