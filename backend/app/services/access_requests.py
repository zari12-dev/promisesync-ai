"""Letting a new company in.

The shape of it: a stranger asks, somebody looks, and only then does anything
exist. Approving creates the organisation and hands over its invite code; the
person signs up with that code and chooses their own password. We never set a
password on anyone's behalf.

Declining records the decision and sends nothing. A rejection email from a
product you have never used is noise, and it also confirms to a prober that
the address reached a real queue.
"""

import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.access_request import (
    APPROVED,
    DECLINED,
    PENDING,
    AccessRequestRecord,
)
from app.models.organisation import OrganisationRecord
from app.models.user import UserRecord
from app.schemas.audit import AuditEventType
from app.services import auth
from app.services.email import Message, deliver

logger = logging.getLogger("promisesync.access")

# One person filling the form repeatedly must not become a mail loop or a
# thousand rows. Generous enough that a genuine retry is never blocked.
MAX_PER_IP_PER_HOUR = 5


class TooManyRequests(RuntimeError):
    """This address has asked too often, too recently."""


def is_admin(user: UserRecord) -> bool:
    """Whether this person may read and decide requests."""
    admins = settings.admin_email_set
    return bool(admins) and user.email.strip().lower() in admins


def _recent_from(session: Session, ip_address: str | None) -> int:
    if not ip_address:
        return 0
    since = datetime.now(timezone.utc) - timedelta(hours=1)
    return (
        session.scalar(
            select(func.count())
            .select_from(AccessRequestRecord)
            .where(
                AccessRequestRecord.ip_address == ip_address,
                AccessRequestRecord.created_at >= since,
            )
        )
        or 0
    )


def _tell_the_admins(record: AccessRequestRecord) -> None:
    """Let the reviewers know somebody is waiting.

    Only on a new request. Somebody correcting their own details should not
    ring the bell again, and a queue that cries wolf stops being read.

    Nothing here can fail the form: `deliver` never raises, and the request
    is already saved before this runs. A reviewer who gets no email still
    finds the request on the page — the email is a convenience, never the
    record.
    """
    admins = sorted(settings.admin_email_set)
    if not admins:
        logger.info("no ADMIN_EMAILS set, so nobody was told about the request")
        return

    body = (
        f"{record.organisation_name} has asked for access to PromiseSync.\n\n"
        f"  Name    : {record.full_name}\n"
        f"  Company : {record.organisation_name}\n"
        f"  Email   : {record.email}\n"
    )
    if record.note:
        body += f"\nThey said:\n\n  {record.note}\n"
    body += (
        f"\nApprove or decline it here:\n\n  {_queue_link()}\n\n"
        "Approving creates their organisation and emails them an invite code. "
        "Nothing exists until you do.\n"
    )

    for admin in admins:
        try:
            deliver(
                Message(
                    to=admin,
                    subject=f"Access request: {record.organisation_name}",
                    body=body,
                )
            )
        except Exception:  # noqa: BLE001 - see below
            # `deliver` is written not to raise, so this should be dead code.
            # It is here because the cost of being wrong is losing somebody's
            # request to a notification about it, and no bug in the mail path
            # is worth that.
            logger.exception("could not tell %s about the request", admin)


def submit(
    session: Session,
    *,
    full_name: str,
    organisation_name: str,
    email: str,
    note: str | None,
    ip_address: str | None,
) -> AccessRequestRecord:
    """Record a request to be let in.

    An address that already has a request waiting updates that one rather than
    adding another, so asking twice is harmless and the reviewer sees one row
    per company instead of a pile.
    """
    if _recent_from(session, ip_address) >= MAX_PER_IP_PER_HOUR:
        raise TooManyRequests

    address = auth.normalise_email(email)

    existing = session.scalar(
        select(AccessRequestRecord).where(
            AccessRequestRecord.email == address,
            AccessRequestRecord.status == PENDING,
        )
    )
    if existing is not None:
        existing.full_name = full_name.strip()
        existing.organisation_name = organisation_name.strip()
        existing.note = (note or "").strip() or None
        session.flush()
        logger.info("access request updated for %s", address)
        return existing

    record = AccessRequestRecord(
        full_name=full_name.strip(),
        organisation_name=organisation_name.strip(),
        email=address,
        note=(note or "").strip() or None,
        ip_address=ip_address,
        status=PENDING,
    )
    session.add(record)
    session.flush()
    logger.info("access request from %s for %r", address, record.organisation_name)
    _tell_the_admins(record)
    return record


def pending(session: Session) -> list[AccessRequestRecord]:
    return list(
        session.scalars(
            select(AccessRequestRecord)
            .where(AccessRequestRecord.status == PENDING)
            .order_by(AccessRequestRecord.created_at.desc())
        )
    )


def listing(session: Session, status: str | None = None) -> list[AccessRequestRecord]:
    statement = select(AccessRequestRecord).order_by(
        AccessRequestRecord.created_at.desc()
    )
    if status:
        statement = statement.where(AccessRequestRecord.status == status)
    return list(session.scalars(statement))


def get(session: Session, request_id: int) -> AccessRequestRecord | None:
    return session.get(AccessRequestRecord, request_id)


def approve(
    session: Session, record: AccessRequestRecord, decided_by: UserRecord
) -> tuple[OrganisationRecord, bool]:
    """Create their organisation and email them the code to join it.

    The organisation starts empty. Signing up with an invite code always works,
    so the requester becomes its first member and sets their own password.

    Returns the organisation and whether the email actually went. A provider
    having a bad minute must not undo an admitted company — the approval
    stands and the reviewer is told to pass the code on by hand.
    """
    if not record.is_pending:
        raise ValueError("That request has already been decided.")

    if auth.find_by_email(session, record.email) is not None:
        raise ValueError("That address already has an account.")

    org = auth.create_organisation(session, record.organisation_name)

    record.status = APPROVED
    record.decided_at = datetime.now(timezone.utc)
    record.decided_by = decided_by.full_name
    record.org_id = org.id
    record.invite_code = org.invite_code

    from app.services.ingest import log_event

    log_event(
        session,
        org.id,
        AuditEventType.ORGANISATION_OPENED,
        f"{org.name} was admitted after requesting access.",
        actor=decided_by.full_name,
        details={"requested_by": record.email},
    )
    session.flush()

    sent = deliver(
        Message(
            to=record.email,
            subject="Your PromiseSync access request was approved",
            body=(
                f"Hello {record.full_name},\n\n"
                f"{org.name} has been set up. Create your account here and enter "
                "the invite code below when asked:\n\n"
                f"  {_signup_link()}\n\n"
                f"  Invite code: {org.invite_code}\n\n"
                "You choose your own password — nobody here has set one for you. "
                "Anyone else from your company can join with the same code.\n"
            ),
        )
    )
    if not sent:
        logger.error(
            "%s was approved but the email did not go — the code must be "
            "passed on by hand",
            record.email,
        )
    return org, sent


def decline(
    session: Session,
    record: AccessRequestRecord,
    decided_by: UserRecord,
    reason: str | None = None,
) -> None:
    """Record that this one was turned down. Nothing is sent."""
    if not record.is_pending:
        raise ValueError("That request has already been decided.")

    record.status = DECLINED
    record.decided_at = datetime.now(timezone.utc)
    record.decided_by = decided_by.full_name
    record.decision_note = (reason or "").strip() or None
    session.flush()
    logger.info("access request from %s declined", record.email)


def _signup_link() -> str:
    return f"{_app_base()}/signup"


def _queue_link() -> str:
    return f"{_app_base()}/access-requests"


def _app_base() -> str:
    base = settings.allowed_origins[0] if settings.allowed_origins else ""
    return base.rstrip("/")
