"""Booking a call against a purchase order, so its recording can be traced.

**The whole point of this module is the meeting's name.** On a free plan the
recording stays on the host's computer and the platform never tells us it
exists. What finds it is a watcher on that computer, and all the watcher has
to go on is the name of the folder the platform wrote — which is the
meeting's topic with a date and time in front of it. So the topic is not a
label for humans; it is the only link between a conversation and an order,
and everything downstream of it fails quietly if it is wrong.

That is why the topic is built here rather than typed by anyone, and why it
is scrubbed of anything a filename cannot hold.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.connectors import zoom
from app.connectors.base import ConnectorError
from app.models.meeting import MeetingRecord
from app.models.purchase_order import PurchaseOrderRecord
from app.schemas.audit import AuditEventType
from app.services import connectors
from app.services.ingest import log_event

DEFAULT_MINUTES = 60

# Windows refuses these in a file or folder name, so the platform must drop
# or replace them before it can write the recording. What it does with them
# is undocumented, and a topic that comes back altered breaks the only link
# between the call and the order — so they never go in.
FORBIDDEN = set('<>:"/\\|?*')

# Zoom's own limit on a topic is 200 characters. Stopping short of it leaves
# room for the date and time the platform puts in front of the folder name.
TOPIC_LIMIT = 190


def safe_in_a_folder_name(text: str) -> str:
    """The same words, with nothing a folder name cannot carry.

    Trailing dots and spaces are taken off as well: Zoom reports error
    10485915 and records nothing at all when a topic ends in one, because
    Windows silently drops them and the path it then tries to write does not
    match the one it meant to.
    """
    kept = "".join(" " if ch in FORBIDDEN or ord(ch) < 32 else ch for ch in text)
    return re.sub(r"\s+", " ", kept).strip(" .")


def meeting_topic(po_number: str, vendor: str) -> str:
    """What the call is called, and therefore what its folder will be called.

    The order number comes first so that it survives being cut short: a
    supplier with a very long name loses the end of their name, never the
    number that says which order this was about.
    """
    order = safe_in_a_folder_name(po_number)
    supplier = safe_in_a_folder_name(vendor)

    room = TOPIC_LIMIT - len(order) - 1
    if len(supplier) > room:
        supplier = supplier[:max(room, 0)].strip(" .")

    return f"{order} {supplier}".strip()


def purchase_order(session: Session, org_id: int, po_number: str) -> PurchaseOrderRecord | None:
    """This organisation's order with this number, or None."""
    return session.scalar(
        select(PurchaseOrderRecord)
        .where(PurchaseOrderRecord.org_id == org_id)
        .where(PurchaseOrderRecord.po_number == po_number)
    )


def meeting_for(session: Session, org_id: int, po_number: str) -> MeetingRecord | None:
    """The call booked for this order, most recent first."""
    return session.scalar(
        select(MeetingRecord)
        .where(MeetingRecord.org_id == org_id)
        .where(MeetingRecord.po_number == po_number)
        .order_by(MeetingRecord.created_at.desc(), MeetingRecord.id.desc())
    )


def meetings_for(session: Session, org_id: int) -> list[MeetingRecord]:
    """Every call booked here, newest first.

    One request rather than one per order: a page that asks separately for
    each of fifty orders is a page that takes fifty round trips to draw.
    """
    return list(
        session.scalars(
            select(MeetingRecord)
            .where(MeetingRecord.org_id == org_id)
            .order_by(MeetingRecord.created_at.desc(), MeetingRecord.id.desc())
        )
    )


def schedule_call(
    session: Session,
    *,
    org_id: int,
    user_id: int | None,
    po_number: str,
    starts_at: datetime | None = None,
    minutes: int = DEFAULT_MINUTES,
    client: httpx.Client | None = None,
) -> tuple[MeetingRecord, bool]:
    """Book the call for this order. Returns the meeting and whether it is new.

    Asking twice gives back the same link rather than a second meeting. An
    order has one conversation with one supplier, and two links would mean
    the manager sent one and the recording landed under the other.
    """
    order = purchase_order(session, org_id, po_number)
    if order is None:
        raise LookupError(po_number)

    existing = meeting_for(session, org_id, po_number)
    if existing is not None:
        return existing, False

    connection = connectors.get_connection(session, org_id, zoom.PROVIDER)
    if connection is None:
        raise ConnectorError(
            "Zoom is not connected yet. Connect it on the Connections page, "
            "then book the call."
        )

    token = connectors.usable_access_token(session, connection, client=client)
    when = starts_at or datetime.now(timezone.utc) + timedelta(minutes=5)

    booked = zoom.create_meeting(
        token,
        topic=meeting_topic(order.po_number, order.vendor),
        start_time=when,
        minutes=minutes,
        agenda=f"Supplier call about {order.po_number} ({order.vendor}).",
        client=client,
    )

    record = MeetingRecord(
        org_id=org_id,
        po_number=order.po_number,
        provider=zoom.PROVIDER,
        meeting_id=booked.meeting_id,
        topic=booked.topic,
        join_url=booked.join_url,
        starts_at=when,
        minutes=minutes,
        auto_recording=booked.auto_recording,
        created_by=user_id,
    )
    session.add(record)
    session.flush()

    log_event(
        session,
        org_id,
        AuditEventType.MEETING_BOOKED,
        f"Zoom call booked for {order.po_number} with {order.vendor}, "
        f"named \"{booked.topic}\", recording {booked.auto_recording}.",
        po_number=order.po_number,
        details={
            "provider": zoom.PROVIDER,
            "meeting_id": booked.meeting_id,
            "topic": booked.topic,
            "auto_recording": booked.auto_recording,
        },
    )
    return record, True
