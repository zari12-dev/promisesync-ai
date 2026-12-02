"""Password hashing and session tokens.

Passwords are hashed with Argon2id. Session tokens are random and only their
SHA-256 is ever stored, so the database never holds anything that could be
replayed as a live session.
"""

import hashlib
import secrets
from datetime import datetime, timedelta, timezone

from pwdlib import PasswordHash

_hasher = PasswordHash.recommended()

SESSION_COOKIE = "promisesync_session"
SESSION_TTL = timedelta(days=14)
MIN_PASSWORD_LENGTH = 8


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    """False for a wrong password, and for a hash this build cannot read."""
    try:
        return _hasher.verify(password, password_hash)
    except Exception:
        return False


def new_session_token() -> str:
    """A fresh opaque token. This is the only time the raw value exists."""
    return secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def session_expiry() -> datetime:
    return datetime.now(timezone.utc) + SESSION_TTL
