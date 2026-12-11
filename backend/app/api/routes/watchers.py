"""Set up, list and switch off the recording watchers on people's computers."""

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.deps import current_user
from app.api.errors import ERROR_RESPONSES, api_error
from app.core.database import get_session
from app.models.user import UserRecord
from app.schemas.api import NewWatcherRequest, WatcherOut, WatcherSetUp
from app.services import watcher_tokens

router = APIRouter(
    prefix="/watchers",
    tags=["watchers"],
    responses=ERROR_RESPONSES,
    dependencies=[Depends(current_user)],
)


@router.get("", response_model=list[WatcherOut])
def list_watchers(
    session: Session = Depends(get_session),
    user: UserRecord = Depends(current_user),
) -> list[WatcherOut]:
    """Every computer set up to send recordings in, and when each last did."""
    return [WatcherOut.model_validate(r) for r in watcher_tokens.for_org(session, user.org_id)]


@router.post("", response_model=WatcherSetUp, status_code=201)
def set_up_watcher(
    body: NewWatcherRequest,
    session: Session = Depends(get_session),
    user: UserRecord = Depends(current_user),
) -> WatcherSetUp:
    """Hand out a credential for one computer. Shown once and not kept.

    Once, because only its hash is stored. Somebody who loses it sets up
    another rather than recovering this one, which is the point: a credential
    that can be read back out of the application could be read by anybody who
    reached the application.
    """
    record, token = watcher_tokens.issue(session, user, body.label)
    session.commit()
    return WatcherSetUp(
        watcher=WatcherOut.model_validate(record),
        token=token,
        buyer=user.full_name or "",
    )


@router.delete("/{watcher_id}", status_code=204)
def stop_watcher(
    watcher_id: int,
    session: Session = Depends(get_session),
    user: UserRecord = Depends(current_user),
) -> None:
    """Switch one computer off. Nothing it sends after this is accepted."""
    if not watcher_tokens.revoke(session, user.org_id, watcher_id):
        raise api_error(404, "NOT_FOUND", "No watcher here to switch off.")
    session.commit()
