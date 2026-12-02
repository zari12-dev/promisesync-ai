"""Accounts and sign-in sessions."""

from datetime import datetime, timezone

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

import secrets

from app.core.security import (
    hash_password,
    hash_token,
    new_session_token,
    session_expiry,
    verify_password,
)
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
    return user if user is not None and user.is_active else None


def clear_expired_sessions(session: Session) -> None:
    """Housekeeping: drop sessions that have run out."""
    session.execute(
        delete(UserSessionRecord).where(UserSessionRecord.expires_at <= datetime.now(timezone.utc))
    )
