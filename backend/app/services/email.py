"""Sending email, without tying the product to one provider.

Three backends, chosen by `EMAIL_BACKEND`:

* **console** (the default) writes the message to the log instead of sending it.
  Nothing has to be signed up for, so password reset and verification work on a
  laptop from the first run, and the link to click is right there in the output.
* **smtp** uses any ordinary mail server, including a free Gmail app password.
* **resend** uses Resend's HTTP API, which suits a host that blocks SMTP ports —
  most free tiers do.

Everything above this module takes `send` and knows nothing else, so swapping
provider is one environment variable and no code.
"""

import logging
import smtplib
from dataclasses import dataclass
from email.message import EmailMessage

import httpx

from app.core.config import settings

logger = logging.getLogger("promisesync.email")

REQUEST_TIMEOUT = 20.0
RESEND_URL = "https://api.resend.com/emails"


class EmailError(RuntimeError):
    """The message could not be handed over for delivery."""


@dataclass
class Message:
    to: str
    subject: str
    body: str

    @property
    def summary(self) -> str:
        return f"to={self.to!r} subject={self.subject!r}"


def _console(message: Message) -> None:
    """Write it out instead of sending it.

    Deliberately prints the whole body: during development the point is to read
    the link, and nothing here is sensitive that the recipient would not see.
    """
    logger.info(
        "EMAIL NOT SENT (EMAIL_BACKEND=console). It would have gone %s\n"
        "%s\n%s\n%s",
        message.summary,
        "-" * 60,
        message.body,
        "-" * 60,
    )


def _smtp(message: Message) -> None:
    if not settings.smtp_host:
        raise EmailError("SMTP_HOST is not set, so email cannot be sent.")

    note = EmailMessage()
    note["From"] = settings.email_from
    note["To"] = message.to
    note["Subject"] = message.subject
    note.set_content(message.body)

    try:
        if settings.smtp_use_ssl:
            server = smtplib.SMTP_SSL(settings.smtp_host, settings.smtp_port, timeout=REQUEST_TIMEOUT)
        else:
            server = smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=REQUEST_TIMEOUT)
        with server:
            if not settings.smtp_use_ssl:
                server.starttls()
            if settings.smtp_username:
                server.login(settings.smtp_username, settings.smtp_password)
            server.send_message(note)
    except (smtplib.SMTPException, OSError) as error:
        raise EmailError(f"The mail server refused the message: {error}") from error


def _resend(message: Message, client: httpx.Client | None = None) -> None:
    if not settings.resend_api_key:
        raise EmailError("RESEND_API_KEY is not set, so email cannot be sent.")

    owned = client is None
    client = client or httpx.Client(timeout=REQUEST_TIMEOUT)
    try:
        response = client.post(
            RESEND_URL,
            headers={"Authorization": f"Bearer {settings.resend_api_key}"},
            json={
                "from": settings.email_from,
                "to": [message.to],
                "subject": message.subject,
                "text": message.body,
            },
        )
    finally:
        if owned:
            client.close()

    if response.status_code >= 300:
        raise EmailError(
            f"Resend refused the message ({response.status_code}). Check the API key "
            "and that the From address uses a domain verified with them."
        )


def send(message: Message, client: httpx.Client | None = None) -> str:
    """Hand a message over for delivery. Returns the backend that took it."""
    backend = (settings.email_backend or "console").strip().lower()

    if backend == "console":
        _console(message)
    elif backend == "smtp":
        _smtp(message)
    elif backend == "resend":
        _resend(message, client)
    else:
        raise EmailError(
            f"EMAIL_BACKEND={backend!r} is not one this build knows "
            "(console, smtp or resend)."
        )

    logger.info("email handed to %s, %s", backend, message.summary)
    return backend


def is_really_sending() -> bool:
    """Whether a message would actually leave the building."""
    return (settings.email_backend or "console").strip().lower() != "console"
