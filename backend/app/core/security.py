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

# Guessing a password is slowed down per email and per address. The window is
# rolling: the counts only look at attempts inside it.
ATTEMPT_WINDOW = timedelta(minutes=15)
MAX_FAILURES_PER_EMAIL = 8
MAX_FAILURES_PER_ADDRESS = 20

# Not a dictionary — just the handful that get tried first
COMMON_PASSWORDS = frozenset(
    {
        "password", "password1", "password123", "passw0rd", "12345678", "123456789",
        "1234567890", "qwerty123", "qwertyuiop", "letmein1", "welcome1", "admin123",
        "iloveyou", "changeme", "secret123", "abc12345", "football", "monkey123",
        "sunshine", "princess", "trustno1", "baseball", "dragon123", "superman",
    }
)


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


def password_problems(password: str, email: str = "") -> list[str]:
    """Everything wrong with a password, in words a person can act on.

    Length alone is a weak rule: "password" clears eight characters. This also
    refuses the few that get guessed first and anything built from the email.
    """
    problems: list[str] = []

    if len(password) < MIN_PASSWORD_LENGTH:
        problems.append(f"it needs at least {MIN_PASSWORD_LENGTH} characters")

    lowered = password.lower()
    if lowered in COMMON_PASSWORDS:
        problems.append("it is one of the most commonly guessed passwords")

    local_part = email.split("@")[0].strip().lower()
    if len(local_part) >= 3 and local_part in lowered:
        problems.append("it must not contain your email address")

    if password and len(set(password)) < 5:
        problems.append("it repeats too few different characters")

    return problems
