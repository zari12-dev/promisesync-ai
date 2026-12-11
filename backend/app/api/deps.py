"""Shared route dependencies."""

from fastapi import Depends, Request
from sqlalchemy.orm import Session

from app.api.errors import api_error
from app.core.database import get_session
from app.core.security import SESSION_COOKIE
from app.models.user import UserRecord
from app.services import auth, watcher_tokens


def current_user(
    request: Request,
    session: Session = Depends(get_session),
) -> UserRecord:
    """The signed-in user, or 401. Put this on everything that is not public."""
    user = auth.user_for_token(session, request.cookies.get(SESSION_COOKIE))
    if user is None:
        raise api_error(401, "NOT_AUTHENTICATED", "Sign in to continue.")
    return user


def bearer_token(request: Request) -> str | None:
    """A credential presented in the Authorization header, if there is one."""
    header = request.headers.get("authorization") or ""
    kind, _, value = header.partition(" ")
    return value.strip() if kind.lower() == "bearer" and value.strip() else None


def uploader(
    request: Request,
    session: Session = Depends(get_session),
) -> UserRecord:
    """Whoever is handing a document in: a signed-in person, or a watcher.

    Deliberately not `current_user` with the token added. A watcher's
    credential sits in a file on somebody's desktop machine, where a signed-in
    session never does, and it may do exactly one thing: hand a document in.
    Were this the same dependency the whole application uses, a copied file
    would read every invoice, every decision and every supplier the company
    has. Keeping it to this one door is the only reason that credential is
    safe to leave lying around.
    """
    user = auth.user_for_token(session, request.cookies.get(SESSION_COOKIE))
    if user is not None:
        return user

    user = watcher_tokens.user_for_token(session, bearer_token(request))
    if user is not None:
        return user

    raise api_error(401, "NOT_AUTHENTICATED", "Sign in to continue.")
