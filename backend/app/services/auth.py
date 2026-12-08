"""Accounts and sign-in sessions."""

from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

import secrets

from app.core.security import (
    ATTEMPT_WINDOW,
    MAX_FAILURES_PER_ADDRESS,
    MAX_FAILURES_PER_EMAIL,
    hash_password,
    hash_token,
    new_session_token,
    session_expiry,
    verify_password,
)
from app.models.login_attempt import LoginAttemptRecord
from app.models.organisation import OrganisationRecord
from app.models.user import UserRecord, UserSessionRecord


def normalise_email(email: str) -> str:
    """Emails are matched case-insensitively, so they are stored lowercased."""
    return email.strip().lower()


def find_by_email(session: Session, email: str) -> UserRecord | None:
    return session.scalar(
        select(UserRecord).where(UserRecord.email == normalise_email(email))
    )


def new_invite_code() -> str:
    """Short, unguessable, and safe to paste into a chat message."""
    return secrets.token_urlsafe(9)


def create_organisation(session: Session, name: str) -> OrganisationRecord:
    """Start a new workspace. Its books begin empty."""
    org = OrganisationRecord(name=name.strip(), invite_code=new_invite_code())
    session.add(org)
    session.flush()
    return org


def find_by_invite_code(session: Session, code: str) -> OrganisationRecord | None:
    """The organisation an invite code belongs to, if any."""
    cleaned = (code or '').strip()
    if not cleaned:
        return None
    return session.scalar(
        select(OrganisationRecord).where(OrganisationRecord.invite_code == cleaned)
    )


def create_user(
    session: Session, org_id: int, email: str, full_name: str, password: str
) -> UserRecord:
    """Make an account inside an organisation."""
    user = UserRecord(
        org_id=org_id,
        email=normalise_email(email),
        full_name=full_name.strip(),
        password_hash=hash_password(password),
        is_active=True,
    )
    session.add(user)
    session.flush()
    return user


def authenticate(session: Session, email: str, password: str) -> UserRecord | None:
    """The user, or None for a wrong email, wrong password or disabled account.

    The password is verified even when no such user exists, so the response
    time does not reveal which emails are registered.
    """
    user = find_by_email(session, email)
    stored = user.password_hash if user else hash_password("no such user")

    if not verify_password(password, stored):
        return None
    if user is None or not user.is_active:
        return None
    if user.organisation is not None and user.organisation.is_closed:
        return None
    return user


def start_session(session: Session, user: UserRecord) -> str:
    """Open a session and return the raw token, the only time it exists."""
    token = new_session_token()
    session.add(
        UserSessionRecord(
            token_hash=hash_token(token),
            user_id=user.id,
            expires_at=session_expiry(),
        )
    )
    session.flush()
    return token


def end_session(session: Session, token: str | None) -> None:
    """Sign this browser out. Unknown tokens are ignored."""
    if not token:
        return
    session.execute(
        delete(UserSessionRecord).where(UserSessionRecord.token_hash == hash_token(token))
    )


def user_for_token(session: Session, token: str | None) -> UserRecord | None:
    """The signed-in user, or None if the token is unknown or expired."""
    if not token:
        return None

    record = session.scalar(
        select(UserSessionRecord).where(UserSessionRecord.token_hash == hash_token(token))
    )
    if record is None:
        return None

    expires_at = record.expires_at
    if expires_at.tzinfo is None:  # SQLite hands back naive datetimes
        expires_at = expires_at.replace(tzinfo=timezone.utc)

    if expires_at <= datetime.now(timezone.utc):
        session.delete(record)
        return None

    user = record.user
    if user is None or not user.is_active:
        return None
    if user.organisation is not None and user.organisation.is_closed:
        # Closing signs everyone out, but a token must not work even if one survives
        return None
    return user


def clear_expired_sessions(session: Session) -> None:
    """Housekeeping: drop sessions that have run out."""
    session.execute(
        delete(UserSessionRecord).where(UserSessionRecord.expires_at <= datetime.now(timezone.utc))
    )


# ---------- slowing down password guessing ----------

def record_attempt(session: Session, email: str, ip_address: str, successful: bool) -> None:
    """Write down that someone tried to sign in, and whether it worked."""
    session.add(
        LoginAttemptRecord(
            email=normalise_email(email),
            ip_address=(ip_address or "unknown")[:64],
            successful=successful,
        )
    )


def _failures_since(session: Session, column, value, since: datetime) -> int:
    return (
        session.scalar(
            select(func.count())
            .select_from(LoginAttemptRecord)
            .where(
                column == value,
                LoginAttemptRecord.successful.is_(False),
                LoginAttemptRecord.created_at >= since,
            )
        )
        or 0
    )


def too_many_failures(session: Session, email: str, ip_address: str) -> bool:
    """Whether this email or this address has guessed wrong too often lately.

    Two limits: one stops a single account being hammered, the other stops one
    address working through a list of accounts.
    """
    since = datetime.now(timezone.utc) - ATTEMPT_WINDOW

    by_email = _failures_since(
        session, LoginAttemptRecord.email, normalise_email(email), since
    )
    if by_email >= MAX_FAILURES_PER_EMAIL:
        return True

    by_address = _failures_since(
        session, LoginAttemptRecord.ip_address, (ip_address or "unknown")[:64], since
    )
    return by_address >= MAX_FAILURES_PER_ADDRESS


def clear_failures(session: Session, email: str) -> None:
    """Forget the failures for an email once it signs in properly."""
    session.execute(
        delete(LoginAttemptRecord).where(
            LoginAttemptRecord.email == normalise_email(email),
            LoginAttemptRecord.successful.is_(False),
        )
    )


def forget_old_attempts(session: Session) -> None:
    """Housekeeping: attempts outside the window are of no further use."""
    session.execute(
        delete(LoginAttemptRecord).where(
            LoginAttemptRecord.created_at < datetime.now(timezone.utc) - timedelta(days=1)
        )
    )


# ---------- changing a password ----------

def change_password(
    session: Session, user: UserRecord, new_password: str, keep_token: str | None = None
) -> None:
    """Set a new password and sign every other browser out.

    If a password is being changed because it may have leaked, leaving the other
    sessions alive would defeat the point.
    """
    user.password_hash = hash_password(new_password)

    statement = delete(UserSessionRecord).where(UserSessionRecord.user_id == user.id)
    if keep_token:
        statement = statement.where(UserSessionRecord.token_hash != hash_token(keep_token))
    session.execute(statement)


# ---------- retiring an organisation ----------

def close_organisation(
    session: Session, organisation: OrganisationRecord, user: UserRecord
) -> None:
    """Retire an organisation without deleting anything.

    Deleting is not an option: the audit trail is append-only and cannot be
    removed, and an audit trail that could be removed would not be worth having.
    Closing stops anyone signing in and signs out everyone who already is, while
    every invoice, decision and audit line stays exactly where it was.
    """
    if organisation.is_closed:
        return

    organisation.closed_at = datetime.now(timezone.utc)
    organisation.closed_by = user.full_name

    # Everyone currently signed in is signed out at once
    members = list(
        session.scalars(select(UserRecord).where(UserRecord.org_id == organisation.id))
    )
    if members:
        session.execute(
            delete(UserSessionRecord).where(
                UserSessionRecord.user_id.in_([m.id for m in members])
            )
        )

    # And the invite code stops working, since joining is pointless now
    organisation.invite_code = f"closed-{secrets.token_urlsafe(6)}"[:32]
    session.flush()


def reopen_organisation(session: Session, organisation: OrganisationRecord) -> str:
    """Bring a closed organisation back, with a fresh invite code."""
    organisation.closed_at = None
    organisation.closed_by = None
    organisation.invite_code = new_invite_code()
    session.flush()
    return organisation.invite_code
