"""Sign up, sign in, sign out, and who am I.

The session token travels in an httpOnly cookie, so page scripts can never read
it and a cross-site scripting bug cannot steal a login.
"""

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy.orm import Session

from app.api.deps import current_user
from app.api.errors import ERROR_RESPONSES, api_error
from app.core.config import settings
from app.core.database import get_session
from app.core.security import SESSION_COOKIE, SESSION_TTL
from app.models.user import UserRecord
from app.schemas.auth import LoginRequest, SignupRequest, UserOut
from app.services import auth

router = APIRouter(prefix="/auth", tags=["auth"], responses=ERROR_RESPONSES)


def set_session_cookie(response: Response, token: str) -> None:
    """One place that decides how the session cookie is written."""
    response.set_cookie(
        key=SESSION_COOKIE,
        value=token,
        max_age=int(SESSION_TTL.total_seconds()),
        httponly=True,
        samesite="lax",
        # Only over HTTPS once this is not local development
        secure=settings.environment != "development",
        path="/",
    )


def as_user_out(user: UserRecord) -> UserOut:
    org = user.organisation
    return UserOut(
        id=user.id,
        email=user.email,
        full_name=user.full_name,
        created_at=user.created_at,
        organisation_id=org.id,
        organisation_name=org.name,
        organisation_invite_code=org.invite_code,
    )


@router.post("/signup", response_model=UserOut, status_code=201)
def signup(
    body: SignupRequest,
    response: Response,
    session: Session = Depends(get_session),
) -> UserOut:
    """Create an account and sign straight in.

    Naming an organisation starts a new, empty workspace. Giving an invite code
    joins the colleague's workspace instead, and their books appear at once.

    Signup is open: anyone who can reach this API can register. That is fine
    while the app runs on localhost, but it MUST be closed before deployment —
    every decision this system records is attributed to a user.
    """
    if auth.find_by_email(session, body.email) is not None:
        raise api_error(409, "EMAIL_TAKEN", "That email already has an account.")

    if body.invite_code:
        org = auth.find_by_invite_code(session, body.invite_code)
        if org is None:
            raise api_error(404, "INVALID_INVITE_CODE", "That invite code is not valid.")
    else:
        org = auth.create_organisation(session, body.organisation_name or "")

    user = auth.create_user(session, org.id, body.email, body.full_name, body.password)
    token = auth.start_session(session, user)
    session.commit()

    set_session_cookie(response, token)
    return as_user_out(user)


@router.post("/login", response_model=UserOut)
def login(
    body: LoginRequest,
    response: Response,
    session: Session = Depends(get_session),
) -> UserOut:
    """Sign in. A wrong email and a wrong password give the same answer."""
    user = auth.authenticate(session, body.email, body.password)
    if user is None:
        raise api_error(401, "BAD_CREDENTIALS", "That email and password do not match.")

    token = auth.start_session(session, user)
    session.commit()

    set_session_cookie(response, token)
    return as_user_out(user)


@router.post("/logout", status_code=204)
def logout(
    request: Request,
    response: Response,
    session: Session = Depends(get_session),
) -> Response:
    """Sign this browser out. The session row is deleted, not just the cookie."""
    auth.end_session(session, request.cookies.get(SESSION_COOKIE))
    session.commit()

    response.delete_cookie(SESSION_COOKIE, path="/")
    return Response(status_code=204, headers=dict(response.headers))


@router.get("/me", response_model=UserOut)
def me(user: UserRecord = Depends(current_user)) -> UserOut:
    """Who is signed in. The frontend calls this to decide what to show."""
    return as_user_out(user)
