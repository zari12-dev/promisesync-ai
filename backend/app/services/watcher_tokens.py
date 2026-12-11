"""Credentials for the recording watcher, which cannot be asked for a password.

One of these lets a program on somebody's computer hand in a transcript, and
nothing else. It never expires on a timer, because a watcher whose credential
went stale would stop sending recordings without saying so, and the first
sign of it would be an invoice nobody could check. It is taken away when
somebody decides to take it away.
"""

import secrets
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import hash_token
from app.models.user import UserRecord
from app.models.watcher_token import WatcherTokenRecord

# A prefix so that one of these is recognisable on sight — in a log, a config
# file or a support ticket — and can be searched for and revoked.
PREFIX = "psw_"

MAX_LABEL = 100


def generate() -> str:
    return PREFIX + secrets.token_urlsafe(32)


def issue(
    session: Session, user: UserRecord, label: str = ""
) -> tuple[WatcherTokenRecord, str]:
    """Make a credential for one computer. The plain text is returned once.

    Once is the whole point: only the hash is stored, so a copy of the
    database does not let anybody send a transcript in.
    """
    token = generate()
    clean = " ".join(label.split())[:MAX_LABEL] or "This computer"
    record = WatcherTokenRecord(
        org_id=user.org_id,
        user_id=user.id,
        token_hash=hash_token(token),
        label=clean,
    )
    session.add(record)
    session.flush()
    return record, token


def user_for_token(session: Session, token: str | None) -> UserRecord | None:
    """Whose watcher this is, or None if the credential is not a live one.

    A revoked credential is refused here rather than deleted, so that a
    machine somebody lost access to leaves a trace of having been set up.
    """
    if not token or not token.startswith(PREFIX):
        return None

    record = session.execute(
        select(WatcherTokenRecord).where(
            WatcherTokenRecord.token_hash == hash_token(token)
        )
    ).scalar_one_or_none()

    if record is None or record.revoked_at is not None:
        return None

    user = session.get(UserRecord, record.user_id)
    if user is None or user.org_id != record.org_id:
        return None     # the user left, or was moved: not this org's watcher

    record.last_used_at = datetime.now(timezone.utc).replace(tzinfo=None)
    return user


def for_org(session: Session, org_id: int) -> list[WatcherTokenRecord]:
    """Every watcher set up here, so somebody can see what is sending in."""
    return list(
        session.execute(
            select(WatcherTokenRecord)
            .where(WatcherTokenRecord.org_id == org_id)
            .order_by(WatcherTokenRecord.id.desc())
        )
        .scalars()
        .all()
    )


def revoke(session: Session, org_id: int, token_id: int) -> bool:
    """Stop one computer sending. Says whether there was one to stop.

    Scoped to the organisation on purpose: an id from somewhere else must not
    be enough to switch off another company's watcher.
    """
    record = session.execute(
        select(WatcherTokenRecord).where(
            WatcherTokenRecord.id == token_id,
            WatcherTokenRecord.org_id == org_id,
        )
    ).scalar_one_or_none()

    if record is None or record.revoked_at is not None:
        return False

    record.revoked_at = datetime.now(timezone.utc).replace(tzinfo=None)
    return True
