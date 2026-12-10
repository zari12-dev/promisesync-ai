"""The front door for companies nobody has invited.

One public endpoint where a stranger asks, and three behind a sign-in where
somebody decides. The public one is the only route in the whole API that
accepts a write without a session, so it is kept as small as it can be.
"""

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy.orm import Session

from app.api.deps import current_user
from app.api.errors import api_error
from app.api.routes.auth import client_address
from app.core.database import get_session
from app.models.access_request import AccessRequestRecord
from app.models.user import UserRecord
from app.schemas.access_request import (
    AccessRequestIn,
    AccessRequestOut,
    ApprovalOut,
    DeclineRequest,
)
from app.services import access_requests

router = APIRouter(prefix="/access-requests", tags=["access"])


def as_out(record: AccessRequestRecord) -> AccessRequestOut:
    return AccessRequestOut(
        id=record.id,
        full_name=record.full_name,
        organisation_name=record.organisation_name,
        email=record.email,
        note=record.note,
        status=record.status,
        created_at=record.created_at,
        decided_at=record.decided_at,
        decided_by=record.decided_by,
        decision_note=record.decision_note,
        invite_code=record.invite_code,
    )


def reviewer(user: UserRecord = Depends(current_user)) -> UserRecord:
    """Only an admin may see or decide requests.

    Not being an admin answers 404 rather than 403: to everybody else these
    routes simply do not exist, which tells a prober nothing about who does
    have the keys.
    """
    if not access_requests.is_admin(user):
        raise api_error(404, "NOT_FOUND", "Not found.")
    return user


@router.post("", status_code=202)
def ask_for_access(
    body: AccessRequestIn,
    request: Request,
    session: Session = Depends(get_session),
) -> dict[str, str]:
    """Ask to be let in. Open to anybody.

    The answer is the same whether this is the first request or the fifth, and
    whether or not the address already has an account. Nothing here confirms
    who is already a customer.
    """
    try:
        access_requests.submit(
            session,
            full_name=body.full_name,
            organisation_name=body.organisation_name,
            email=body.email,
            note=body.note,
            ip_address=client_address(request),
        )
    except access_requests.TooManyRequests:
        raise api_error(
            429,
            "TOO_MANY_REQUESTS",
            "That is a lot of requests from one place. Try again in an hour.",
        )
    session.commit()
    return {
        "detail": (
            "Thanks — your request is with us. We will email you if it is "
            "approved."
        )
    }


@router.get("", response_model=list[AccessRequestOut])
def list_requests(
    status: str | None = None,
    _: UserRecord = Depends(reviewer),
    session: Session = Depends(get_session),
) -> list[AccessRequestOut]:
    """Every request, newest first. Pass ?status=pending to narrow it."""
    return [as_out(r) for r in access_requests.listing(session, status)]


@router.post("/{request_id}/approve", response_model=ApprovalOut)
def approve(
    request_id: int,
    user: UserRecord = Depends(reviewer),
    session: Session = Depends(get_session),
) -> ApprovalOut:
    """Create their organisation and send them the code to join it."""
    record = access_requests.get(session, request_id)
    if record is None:
        raise api_error(404, "NOT_FOUND", "No such request.")
    try:
        org, sent = access_requests.approve(session, record, user)
    except ValueError as exc:
        raise api_error(409, "ALREADY_DECIDED", str(exc))
    session.commit()
    return ApprovalOut(
        organisation_name=org.name,
        invite_code=org.invite_code,
        # What actually happened, not what was configured to happen. A
        # reviewer told "emailed" when it bounced would never follow up.
        email_sent=sent,
    )


@router.post("/{request_id}/decline", status_code=204)
def decline(
    request_id: int,
    body: DeclineRequest,
    response: Response,
    user: UserRecord = Depends(reviewer),
    session: Session = Depends(get_session),
) -> None:
    """Turn one down. Nothing is sent to them."""
    record = access_requests.get(session, request_id)
    if record is None:
        raise api_error(404, "NOT_FOUND", "No such request.")
    try:
        access_requests.decline(session, record, user, body.reason)
    except ValueError as exc:
        raise api_error(409, "ALREADY_DECIDED", str(exc))
    session.commit()
