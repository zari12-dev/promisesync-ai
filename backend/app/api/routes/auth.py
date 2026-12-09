"""Sign up, sign in, sign out, and who am I.

The session token travels in an httpOnly cookie, so page scripts can never read
it and a cross-site scripting bug cannot steal a login.
"""

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy.orm import Session

from app.api.deps import current_user
from app.api.errors import ERROR_RESPONSES, api_error
from app.core.config import settings
from app.schemas.audit import AuditEventType
from app.services.ingest import log_event
from app.core.database import get_session
from app.core.security import (
    ATTEMPT_WINDOW,
    SESSION_COOKIE,
    SESSION_TTL,
    password_problems,
    verify_password,
)
from app.models.user import UserRecord
from app.schemas.auth import (
    ForgotPasswordRequest,
    LoginRequest,
    PasswordConfirm,
    ResetPasswordRequest,
    TokenRequest,
    PasswordChangeRequest,
    SignupRequest,
    UserOut,
)
from app.services import accounts, auth

router = APIRouter(prefix="/auth", tags=["auth"], responses=ERROR_RESPONSES)


def set_session_cookie(response: Response, token: str) -> None:
    """One place that decides how the session cookie is written."""
    response.set_cookie(
        key=SESSION_COOKIE,
        value=token,
        max_age=int(SESSION_TTL.total_seconds()),
        httponly=True,
        # Lax locally, none once deployed: the app and the API are different
        # sites there, and a Lax cookie would never be sent
        samesite=settings.session_samesite,
        secure=settings.session_cookie_secure,
        path="/",
    )


def reject_weak_password(password: str, email: str) -> None:
    """Refuse a password a person could guess, saying exactly why."""
    problems = password_problems(password, email)
    if problems:
        raise api_error(422, "WEAK_PASSWORD", "That password will not do: " + "; ".join(problems) + ".")


def client_address(request: Request) -> str:
    """Best guess at who is calling, for the rate limiter."""
    return request.client.host if request.client else "unknown"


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
        organisation_closed=org.is_closed,
        email_verified=user.email_verified_at is not None,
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

    Whether a new organisation may be started at all is controlled by
    ALLOW_OPEN_SIGNUP. Joining with an invite code always works.
    """
    reject_weak_password(body.password, body.email)

    if auth.find_by_email(session, body.email) is not None:
        raise api_error(409, "EMAIL_TAKEN", "That email already has an account.")

    if body.invite_code:
        org = auth.find_by_invite_code(session, body.invite_code)
        if org is None:
            raise api_error(404, "INVALID_INVITE_CODE", "That invite code is not valid.")
        if org.is_closed:
            raise api_error(404, "INVALID_INVITE_CODE", "That invite code is not valid.")
    else:
        if not settings.allow_open_signup:
            raise api_error(
                403,
                "SIGNUP_CLOSED",
                "New organisations are not open here. Ask a colleague for an "
                "invite code to join theirs.",
            )
        org = auth.create_organisation(session, body.organisation_name or "")

    user = auth.create_user(session, org.id, body.email, body.full_name, body.password)
    token = auth.start_session(session, user)
    session.commit()

    set_session_cookie(response, token)
    return as_user_out(user)


@router.post("/login", response_model=UserOut)
def login(
    body: LoginRequest,
    request: Request,
    response: Response,
    session: Session = Depends(get_session),
) -> UserOut:
    """Sign in. A wrong email and a wrong password give the same answer.

    Repeated failures are counted per email and per address, so a password
    cannot simply be guessed over and over.
    """
    address = client_address(request)

    if auth.too_many_failures(session, body.email, address):
        minutes = int(ATTEMPT_WINDOW.total_seconds() // 60)
        raise api_error(
            429,
            "TOO_MANY_ATTEMPTS",
            f"Too many failed sign-in attempts. Try again in {minutes} minutes.",
        )

    user = auth.authenticate(session, body.email, body.password)

    if user is None:
        auth.record_attempt(session, body.email, address, successful=False)
        session.commit()
        raise api_error(401, "BAD_CREDENTIALS", "That email and password do not match.")

    auth.record_attempt(session, body.email, address, successful=True)
    auth.clear_failures(session, body.email)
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


@router.post("/password", response_model=UserOut)
def change_password(
    body: PasswordChangeRequest,
    request: Request,
    response: Response,
    session: Session = Depends(get_session),
    user: UserRecord = Depends(current_user),
) -> UserOut:
    """Change your own password. Every other browser is signed out.

    The current password is required, so someone who walks up to an unlocked
    screen cannot lock the real owner out of their account.
    """
    if not verify_password(body.current_password, user.password_hash):
        raise api_error(403, "WRONG_PASSWORD", "Your current password is not right.")

    reject_weak_password(body.new_password, user.email)

    token = request.cookies.get(SESSION_COOKIE)
    auth.change_password(session, user, body.new_password, keep_token=token)
    session.commit()

    return as_user_out(user)


@router.post("/organisation/close", response_model=UserOut)
def close_organisation(
    body: PasswordConfirm,
    session: Session = Depends(get_session),
    user: UserRecord = Depends(current_user),
) -> UserOut:
    """Retire your organisation. Nothing is deleted.

    Your password is required, so someone at an unlocked screen cannot shut a
    company's workspace down. Everyone is signed out, the invite code stops
    working, and every invoice, decision and audit line stays exactly as it is.
    """
    if not verify_password(body.password, user.password_hash):
        raise api_error(403, "WRONG_PASSWORD", "Your password is not right.")

    organisation = user.organisation
    if organisation.is_closed:
        raise api_error(409, "ALREADY_CLOSED", "This organisation is already closed.")

    log_event(
        session,
        organisation.id,
        AuditEventType.ORGANISATION_CLOSED,
        f"{user.full_name} closed {organisation.name}.",
        actor=user.full_name,
        details={"organisation": organisation.name},
    )
    auth.close_organisation(session, organisation, user)
    session.commit()

    response_body = as_user_out(user)
    return response_body


@router.post("/password/forgot", status_code=202)
def forgot_password(
    body: ForgotPasswordRequest,
    request: Request,
    session: Session = Depends(get_session),
) -> dict[str, str]:
    """Email a reset link.

    The answer is the same whether or not that address has an account. Saying
    "no such user" would turn this into a way to find out who is registered.
    The attempt is counted too, so it cannot be used to send mail repeatedly.
    """
    address = client_address(request)

    if auth.too_many_failures(session, body.email, address):
        minutes = int(ATTEMPT_WINDOW.total_seconds() // 60)
        raise api_error(
            429,
            "TOO_MANY_ATTEMPTS",
            f"Too many attempts. Try again in {minutes} minutes.",
        )

    auth.record_attempt(session, body.email, address, successful=False)
    accounts.send_reset_link(session, body.email)
    session.commit()

    return {
        "detail": "If that address has an account, a reset link is on its way."
    }


@router.post("/password/reset", response_model=UserOut)
def reset_password(
    body: ResetPasswordRequest,
    response: Response,
    session: Session = Depends(get_session),
) -> UserOut:
    """Set a new password from the emailed link, then sign in."""
    peek = accounts.claim_preview(session, body.token)
    reject_weak_password(body.new_password, peek.email if peek else "")

    user = accounts.reset_password(session, body.token, body.new_password)
    if user is None:
        raise api_error(
            400,
            "INVALID_RESET_LINK",
            "That link is not valid any more. Ask for a new one.",
        )

    auth.clear_failures(session, user.email)
    token = auth.start_session(session, user)
    session.commit()

    set_session_cookie(response, token)
    return as_user_out(user)


@router.post("/email/verify", response_model=UserOut)
def verify_email(
    body: TokenRequest,
    session: Session = Depends(get_session),
) -> UserOut:
    """Confirm an address from the emailed link."""
    user = accounts.verify_email(session, body.token)
    if user is None:
        raise api_error(
            400,
            "INVALID_VERIFY_LINK",
            "That link is not valid any more. Ask for a new one.",
        )
    session.commit()
    return as_user_out(user)


@router.post("/email/verify/resend", status_code=202)
def resend_verification(
    session: Session = Depends(get_session),
    user: UserRecord = Depends(current_user),
) -> dict[str, str]:
    """Send the confirmation link again."""
    if user.email_verified_at is not None:
        raise api_error(409, "ALREADY_VERIFIED", "That address is already confirmed.")

    accounts.send_verification_link(session, user)
    session.commit()
    return {"detail": "A confirmation link is on its way."}
