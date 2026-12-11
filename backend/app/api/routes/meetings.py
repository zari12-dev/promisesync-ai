"""Book the supplier call for a purchase order, and read back its link."""

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.deps import current_user
from app.api.errors import ERROR_RESPONSES, api_error
from app.connectors.base import ConnectorError
from app.core.database import get_session
from app.models.user import UserRecord
from app.schemas.api import MeetingOut, NewMeetingRequest
from app.services import po_meetings

router = APIRouter(
    prefix="/purchase-orders",
    tags=["purchase orders"],
    responses=ERROR_RESPONSES,
    dependencies=[Depends(current_user)],
)


@router.get("/meetings", response_model=list[MeetingOut])
def list_meetings(
    session: Session = Depends(get_session),
    user: UserRecord = Depends(current_user),
) -> list[MeetingOut]:
    """Every call booked here, so a page of orders needs one request, not many."""
    return [MeetingOut.model_validate(m) for m in po_meetings.meetings_for(session, user.org_id)]


@router.get("/{po_number}/meeting", response_model=MeetingOut)
def read_meeting(
    po_number: str,
    session: Session = Depends(get_session),
    user: UserRecord = Depends(current_user),
) -> MeetingOut:
    """The call booked for this order, if one has been."""
    meeting = po_meetings.meeting_for(session, user.org_id, po_number)
    if meeting is None:
        raise api_error(404, "NOT_FOUND", "No call has been booked for this order.")
    return MeetingOut.model_validate(meeting)


@router.post("/{po_number}/meeting", response_model=MeetingOut)
def book_meeting(
    po_number: str,
    body: NewMeetingRequest | None = None,
    session: Session = Depends(get_session),
    user: UserRecord = Depends(current_user),
) -> MeetingOut:
    """Book the call, and hand back the link to send the supplier.

    Asking again returns the same link rather than booking a second call:
    two links would mean the supplier joined one meeting while the recording
    was filed under the other.
    """
    wanted = body or NewMeetingRequest()
    try:
        meeting, _ = po_meetings.schedule_call(
            session,
            org_id=user.org_id,
            user_id=user.id,
            po_number=po_number,
            starts_at=wanted.starts_at,
            minutes=wanted.minutes,
        )
    except LookupError:
        raise api_error(404, "NOT_FOUND", "No purchase order here with that number.")
    except ConnectorError as error:
        raise api_error(502, "CONNECTOR_FAILED", str(error))

    session.commit()
    return MeetingOut.model_validate(meeting)
