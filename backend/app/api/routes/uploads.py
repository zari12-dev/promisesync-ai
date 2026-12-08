"""Upload purchase orders, invoices and call transcripts."""

from fastapi import APIRouter, Depends, File, UploadFile
from sqlalchemy.orm import Session

from app.api.deps import current_user
from app.api.errors import ERROR_RESPONSES, api_error
from app.core.config import settings
from app.core.database import get_session
from app.models.user import UserRecord
from app.schemas.api import FileReport, UploadResponse
from app.services.ingest import ingest_files

router = APIRouter(
    prefix="/uploads",
    tags=["uploads"],
    responses=ERROR_RESPONSES,
    dependencies=[Depends(current_user)],
)


@router.post("", response_model=UploadResponse)
async def upload_documents(
    files: list[UploadFile] = File(..., description=".csv, .pdf, .vtt or .eml files"),
    session: Session = Depends(get_session),
    user: UserRecord = Depends(current_user),
) -> UploadResponse:
    """Read every uploaded file through its parser, save it, then re-match.

    Files are processed purchase orders first, then transcripts, then invoices,
    whatever order they were dropped in, so an invoice is always matched against
    data that is already saved.
    """
    if not files:
        raise api_error(400, "NO_FILES", "No files were sent.")

    payload: list[tuple[str, bytes]] = []
    oversize: list[FileReport] = []

    for upload in files:
        content = await upload.read()
        name = upload.filename or "unnamed"
        if len(content) > settings.max_upload_bytes:
            oversize.append(
                FileReport(
                    filename=name,
                    kind="unknown",
                    ok=False,
                    outcome="too_large",
                    message=f"Larger than the {settings.max_upload_mb} MB limit.",
                    errors=[f"{len(content) / 1024 / 1024:.1f} MB exceeds the upload limit"],
                )
            )
            continue
        if not content:
            oversize.append(
                FileReport(
                    filename=name,
                    kind="unknown",
                    ok=False,
                    outcome="rejected",
                    message="The file is empty.",
                    errors=["Empty file"],
                )
            )
            continue
        payload.append((name, content))

    if not payload:
        return UploadResponse(reports=oversize, invoices_touched=[])

    response = ingest_files(
        session,
        user.org_id,
        payload,
        user_id=user.id,
        # Decides who is the buyer in an email thread: our own domain
        org_domain=user.email.partition('@')[2],
    )
    response.reports = oversize + response.reports
    return response
