"""Shared route dependencies."""

from fastapi import Depends, Request
from sqlalchemy.orm import Session

from app.api.errors import api_error
from app.core.database import get_session
from app.core.security import SESSION_COOKIE
from app.models.user import UserRecord
from app.services import auth


def current_user(
    request: Request,
    session: Session = Depends(get_session),
) -> UserRecord:
    """The signed-in user, or 401. Put this on everything that is not public."""
    user = auth.user_for_token(session, request.cookies.get(SESSION_COOKIE))
    if user is None:
        raise api_error(401, "NOT_AUTHENTICATED", "Sign in to continue.")
    return user
