"""The files behind the numbers, so a decision can be re-examined."""

from fastapi import APIRouter, Depends
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.api.deps import current_user
from app.api.errors import ERROR_RESPONSES, api_error
from app.core.database import get_session
from app.models.user import UserRecord
from app.schemas.api import DocumentOut
from app.services import documents

router = APIRouter(
    prefix="/documents",
    tags=["documents"],
    responses=ERROR_RESPONSES,
    dependencies=[Depends(current_user)],
)


def as_document_out(record) -> DocumentOut:
    return DocumentOut(
        id=record.id,
        filename=record.filename,
        kind=record.kind,
        content_type=record.content_type,
        size_bytes=record.size_bytes,
        invoice_number=record.invoice_number,
        po_number=record.po_number,
        uploaded_at=record.uploaded_at,
        uploaded_by=record.uploaded_by.full_name if record.uploaded_by else None,
    )


@router.get("", response_model=list[DocumentOut])
def list_documents(
    session: Session = Depends(get_session),
    user: UserRecord = Depends(current_user),
) -> list[DocumentOut]:
    """Every file your organisation has uploaded, newest first."""
    return [as_document_out(d) for d in documents.listing(session, user.org_id)]


@router.get("/{document_id}/download")
def download(
    document_id: int,
    session: Session = Depends(get_session),
    user: UserRecord = Depends(current_user),
) -> Response:
    """The original file, exactly as it was uploaded."""
    record = documents.get(session, user.org_id, document_id)
    if record is None:
        raise api_error(404, "DOCUMENT_NOT_FOUND", "That file is not in your organisation.")

    return Response(
        content=record.content,
        media_type=record.content_type,
        headers={
            # inline so a PDF opens in the browser rather than landing in Downloads
            "Content-Disposition": f'inline; filename="{record.filename}"',
            "Content-Length": str(record.size_bytes),
        },
    )
