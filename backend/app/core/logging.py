"""Logging that is readable on a laptop and machine-readable once deployed.

A hosted log viewer wants one JSON object per line so it can filter and search;
a person at a terminal wants a sentence. The format follows the environment, so
neither has to put up with the other's.

Every line carries the request id, which is also returned to the caller in the
`X-Request-ID` header. That is the whole point: someone reports "it failed at
about three o'clock", and instead of guessing you ask for the id they were
shown and find the exact request.

Nothing here logs a password, a token, a secret or a request body. Emails are
logged only as the hash-like prefix of the organisation, not the address.
"""

import json
import logging
import sys
import uuid
from contextvars import ContextVar

from app.core.config import settings

# Set per request by the middleware, read by the formatter
request_id: ContextVar[str] = ContextVar("request_id", default="-")

QUIET = ("uvicorn.access",)  # ours is better: it carries the request id


def new_request_id() -> str:
    return uuid.uuid4().hex[:16]


class JsonFormatter(logging.Formatter):
    """One JSON object per line, for a log viewer to index."""

    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "time": self.formatTime(record, "%Y-%m-%dT%H:%M:%S%z"),
            "level": record.levelname,
            "logger": record.name,
            "request_id": request_id.get(),
            "message": record.getMessage(),
        }
        # Anything the caller attached with extra={...}
        for key, value in getattr(record, "context", {}).items():
            payload[key] = value
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload, default=str)


class PlainFormatter(logging.Formatter):
    """A sentence, for a person watching a terminal."""

    def format(self, record: logging.LogRecord) -> str:
        context = getattr(record, "context", {})
        extra = " ".join(f"{k}={v}" for k, v in context.items())
        line = f"{record.levelname:<7} {record.name:<22} {record.getMessage()}"
        if extra:
            line = f"{line}  {extra}"
        if record.exc_info:
            line = f"{line}\n{self.formatException(record.exc_info)}"
        return line


def configure() -> None:
    """Set logging up once, at startup."""
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter() if not settings.is_development else PlainFormatter())

    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(logging.INFO)

    for name in QUIET:
        logging.getLogger(name).handlers = []
        logging.getLogger(name).propagate = False


def log(logger: logging.Logger, level: int, message: str, **context) -> None:
    """Log with structured context that both formatters understand."""
    logger.log(level, message, extra={"context": context})
