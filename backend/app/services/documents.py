"""Keeping the uploaded files, so evidence can be produced later."""

import hashlib

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.document import DocumentRecord

CONTENT_TYPES = {
    "purchase_orders": "text/csv",
    "invoice": "application/pdf",
    "transcript": "text/vtt",
    "email": "message/rfc822",
}


def digest(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def store(
    session: Session,
    org_id: int,
    filename: str,
    kind: str,
    content: bytes,
    *,
    user_id: int | None = None,
    invoice_number: str | None = None,
    po_number: str | None = None,
) -> DocumentRecord:
    """Keep a file, or update what we know about one already held.

    The same bytes uploaded twice are stored once: the hash is the identity, so
    re-uploading an invoice does not duplicate the document behind it.
    """
    file_hash = digest(content)

    existing = session.scalar(
        select(DocumentRecord).where(
            DocumentRecord.org_id == org_id, DocumentRecord.file_hash == file_hash
        )
    )
    if existing is not None:
        # A later upload may tell us what the file turned into
        existing.invoice_number = invoice_number or existing.invoice_number
        existing.po_number = po_number or existing.po_number
        existing.filename = filename or existing.filename
        session.flush()
        return existing

    record = DocumentRecord(
        org_id=org_id,
        filename=filename,
        kind=kind,
        content_type=CONTENT_TYPES.get(kind, "application/octet-stream"),
        file_hash=file_hash,
        size_bytes=len(content),
        content=content,
        invoice_number=invoice_number,
        po_number=po_number,
        uploaded_by_user_id=user_id,
    )
    session.add(record)
    session.flush()
    return record


def for_invoice(session: Session, org_id: int, invoice_number: str) -> list[DocumentRecord]:
    """Every file behind one invoice: the PDF, and the PO export and calls for its PO."""
    return list(
        session.scalars(
            select(DocumentRecord)
            .where(
                DocumentRecord.org_id == org_id,
                DocumentRecord.invoice_number == invoice_number,
            )
            .order_by(DocumentRecord.uploaded_at)
        )
    )


def get(session: Session, org_id: int, document_id: int) -> DocumentRecord | None:
    """One document, and only if it belongs to this organisation."""
    return session.scalar(
        select(DocumentRecord).where(
            DocumentRecord.id == document_id, DocumentRecord.org_id == org_id
        )
    )


def listing(session: Session, org_id: int, limit: int = 200) -> list[DocumentRecord]:
    return list(
        session.scalars(
            select(DocumentRecord)
            .where(DocumentRecord.org_id == org_id)
            .order_by(DocumentRecord.uploaded_at.desc(), DocumentRecord.id.desc())
            .limit(limit)
        )
    )
