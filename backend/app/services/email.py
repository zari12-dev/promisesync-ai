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
import time
from dataclasses import dataclass
from email.message import EmailMessage

import httpx

from app.core.config import settings

logger = logging.getLogger("promisesync.email")

REQUEST_TIMEOUT = 20.0
RESEND_URL = "https://api.resend.com/emails"

# How long to wait before each retry. Two retries, both quick: a reviewer is
# watching a spinner, and a provider that is still down after two seconds is
# down for longer than anyone should be made to wait at a form.
BACKOFF = (0.5, 1.5)

# Statuses worth trying again. Everything else — a bad key, an unverified
# sender domain, a malformed address — fails the same way however often it
# is asked, so retrying only delays the error.
RETRYABLE_STATUS = {408, 429, 500, 502, 503, 504}


class EmailError(RuntimeError):
    """The message could not be handed over for delivery.

    `retryable` says whether trying again might work. A timeout might; a
    rejected API key never will.
    """

    def __init__(self, message: str, *, retryable: bool = False) -> None:
        super().__init__(message)
        self.retryable = retryable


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
    except smtplib.SMTPAuthenticationError as error:
        raise EmailError(
            f"The mail server rejected the username and password: {error}"
        ) from error
    except (smtplib.SMTPException, OSError) as error:
        # Could not reach it, or it was too busy. Both are worth another go.
        raise EmailError(
            f"The mail server refused the message: {error}", retryable=True
        ) from error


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
    except httpx.HTTPError as error:
        # Never reached them at all — a blip, a DNS wobble, a timeout.
        raise EmailError(f"Could not reach Resend: {error}", retryable=True) from error
    finally:
        if owned:
            client.close()

    if response.status_code >= 300:
        raise EmailError(
            f"Resend refused the message ({response.status_code}). Check the API key "
            "and that the From address uses a domain verified with them.",
            retryable=response.status_code in RETRYABLE_STATUS,
        )


def _once(message: Message, backend: str, client: httpx.Client | None) -> None:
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


def send(message: Message, client: httpx.Client | None = None) -> str:
    """Hand a message over for delivery, retrying a blip.

    Raises EmailError if it could not be handed over. Most of the app should
    call `deliver` instead — this one is for scripts and tests that want to
    see exactly why something failed.
    """
    backend = (settings.email_backend or "console").strip().lower()

    for attempt in range(len(BACKOFF) + 1):
        try:
            _once(message, backend, client)
            break
        except EmailError as error:
            last = attempt == len(BACKOFF)
            if last or not error.retryable:
                raise
            logger.warning(
                "email attempt %d failed (%s), trying again", attempt + 1, error
            )
            time.sleep(BACKOFF[attempt])

    logger.info("email handed to %s, %s", backend, message.summary)
    return backend


def deliver(message: Message) -> bool:
    """Try to send, and carry on either way. Returns whether it went.

    Nothing the user was doing should collapse because a mail provider had a
    bad minute — least of all password reset, where the endpoint is built to
    answer identically whether or not the address has an account. If a failed
    send raised, an error would mean "this account exists", which is the one
    thing that endpoint must never reveal.

    The failure is logged loudly, with the request id, so it is findable.
    """
    try:
        send(message)
        return True
    except EmailError as error:
        logger.error("email NOT delivered, %s: %s", message.summary, error)
        return False


def is_really_sending() -> bool:
    """Whether a message would actually leave the building."""
    return (settings.email_backend or "console").strip().lower() != "console"
