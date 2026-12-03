"""Encrypting the ERP tokens kept in the database.

A refresh token is a long-lived key to a customer's accounting system, so it is
never stored as it arrives. Fernet gives authenticated encryption, so a token
that has been tampered with fails to decrypt rather than being used.
"""

from functools import lru_cache

from cryptography.fernet import Fernet, InvalidToken

from app.core.config import settings

MISSING_KEY = (
    "ENCRYPTION_KEY is not set. Generate one with:\n"
    '  python -c "from cryptography.fernet import Fernet; '
    'print(Fernet.generate_key().decode())"\n'
    "and put it in backend/.env. Changing it later makes stored tokens unreadable, "
    "and every connection has to be re-authorised."
)


@lru_cache(maxsize=1)
def _cipher() -> Fernet:
    key = settings.encryption_key.strip()
    if not key:
        raise RuntimeError(MISSING_KEY)
    try:
        return Fernet(key.encode("utf-8"))
    except (ValueError, TypeError) as error:
        raise RuntimeError(f"ENCRYPTION_KEY is not a valid Fernet key: {error}") from error


def encrypt(value: str) -> str:
    """Encrypt a token for storage."""
    return _cipher().encrypt(value.encode("utf-8")).decode("ascii")


def decrypt(value: str) -> str | None:
    """Read a stored token back, or None if the key no longer matches it."""
    try:
        return _cipher().decrypt(value.encode("ascii")).decode("utf-8")
    except (InvalidToken, ValueError):
        return None


def reset_cache() -> None:
    """Forget the cached cipher. Used by tests that set a key at runtime."""
    _cipher.cache_clear()
