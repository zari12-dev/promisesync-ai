"""Password reset and email verification.

Both are the same shape — email a one-time link, accept it once — so they share
one token table and one set of rules:

* the token is random and only its SHA-256 is stored
* it expires, and using it marks it used
* issuing a new one cancels any outstanding token for that purpose, so a link
  sent to an old mailbox stops working the moment a newer one is requested
* **resetting a password signs every session out**, since the reason for
  resetting is usually that someone else may have the old one
"""

from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.security import hash_password, hash_token, new_session_token
from app.models.email_token import RESET, VERIFY, EmailTokenRecord
from app.models.user import UserRecord, UserSessionRecord
from app.services.email import Message, deliver

RESET_TTL = timedelta(hours=1)
VERIFY_TTL = timedelta(days=3)


def _issue(session: Session, user: UserRecord, purpose: str, ttl: timedelta) -> str:
    """A fresh link for this purpose, cancelling any still outstanding."""
    session.execute(
        delete(EmailTokenRecord).where(
            EmailTokenRecord.user_id == user.id,
            EmailTokenRecord.purpose == purpose,
            EmailTokenRecord.used_at.is_(None),
        )
    )

    token = new_session_token()
    session.add(
        EmailTokenRecord(
            token_hash=hash_token(token),
            user_id=user.id,
            purpose=purpose,
            expires_at=datetime.now(timezone.utc) + ttl,
        )
    )
    session.flush()
    return token


def claim(session: Session, token: str, purpose: str) -> UserRecord | None:
    """The user this token belongs to, marking it used. None if it is no good."""
    if not token:
        return None

    record = session.scalar(
        select(EmailTokenRecord).where(
            EmailTokenRecord.token_hash == hash_token(token),
            EmailTokenRecord.purpose == purpose,
        )
    )
    if record is None or record.used_at is not None:
        return None

    expires_at = record.expires_at
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    if expires_at <= datetime.now(timezone.utc):
        return None

    record.used_at = datetime.now(timezone.utc)

    user = record.user
    if user is None or not user.is_active:
        return None
    if user.organisation is not None and user.organisation.is_closed:
        return None
    return user


def claim_preview(session: Session, token: str) -> UserRecord | None:
    """Who a reset token belongs to, without spending it.

    Used only so the new password can be checked against their own email
    address before the token is consumed; a failed strength check must not
    waste the link.
    """
    if not token:
        return None
    record = session.scalar(
        select(EmailTokenRecord).where(
            EmailTokenRecord.token_hash == hash_token(token),
            EmailTokenRecord.purpose == RESET,
            EmailTokenRecord.used_at.is_(None),
        )
    )
    return record.user if record is not None else None


def app_link(path: str, token: str) -> str:
    """A link into the app, not the API: the person clicks it in their mail."""
    base = settings.allowed_origins[0] if settings.allowed_origins else ""
    return f"{base.rstrip('/')}{path}?token={token}"


# ---------- resetting a forgotten password ----------

def send_reset_link(session: Session, email: str) -> bool:
    """Email a reset link, if that address has a usable account.

    Returns whether one was sent, for logging only — the endpoint must answer
    the same either way, or it becomes a way to discover who has an account.
    """
    from app.services.auth import find_by_email

    user = find_by_email(session, email)
    if user is None or not user.is_active:
        return False
    if user.organisation is not None and user.organisation.is_closed:
        return False

    token = _issue(session, user, RESET, RESET_TTL)
    hours = int(RESET_TTL.total_seconds() // 3600)

    deliver(
        Message(
            to=user.email,
            subject="Reset your PromiseSync password",
            body=(
                f"Hello {user.full_name},\n\n"
                "Someone asked to reset the password for this account. Open the "
                f"link below within {hours} hour(s) to choose a new one:\n\n"
                f"  {app_link('/reset-password', token)}\n\n"
                "If that was not you, nothing has changed and you can ignore this "
                "message. Your current password still works.\n"
            ),
        )
    )
    return True


def reset_password(session: Session, token: str, new_password: str) -> UserRecord | None:
    """Set a new password from a reset link, and sign every session out."""
    user = claim(session, token, RESET)
    if user is None:
        return None

    user.password_hash = hash_password(new_password)
    # Whoever may have had the old password is signed out everywhere
    session.execute(delete(UserSessionRecord).where(UserSessionRecord.user_id == user.id))
    session.flush()
    return user


# ---------- proving the address is theirs ----------

def send_verification_link(session: Session, user: UserRecord) -> None:
    token = _issue(session, user, VERIFY, VERIFY_TTL)
    days = VERIFY_TTL.days

    deliver(
        Message(
            to=user.email,
            subject="Confirm your email address",
            body=(
                f"Hello {user.full_name},\n\n"
                "Please confirm this address so decisions recorded under your name "
                "can be traced back to a mailbox you control. The link is good for "
                f"{days} days:\n\n"
                f"  {app_link('/verify-email', token)}\n"
            ),
        )
    )


def verify_email(session: Session, token: str) -> UserRecord | None:
    user = claim(session, token, VERIFY)
    if user is None:
        return None

    user.email_verified_at = datetime.now(timezone.utc)
    session.flush()
    return user


def forget_spent_tokens(session: Session) -> None:
    """Housekeeping: tokens long past their expiry are of no further use."""
    session.execute(
        delete(EmailTokenRecord).where(
            EmailTokenRecord.expires_at < datetime.now(timezone.utc) - timedelta(days=7)
        )
    )
