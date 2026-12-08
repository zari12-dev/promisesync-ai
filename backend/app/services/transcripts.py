"""Pulling meeting transcripts in, and turning them into deals.

Nothing here decides anything. A transcript fetched from Zoom, Teams or Meet is
turned into the same `Transcript` shape an uploaded .vtt produces, and then
handed to the deal extractor and the matching rules that were already in use —
so a promise means the same thing whether it was uploaded by hand, said on a
call, or written in an email.
"""

from datetime import datetime, timezone

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.connectors.base import FIRST_SYNC_DAYS, ConnectorError
from app.extraction.deals import extract_deals
from app.models.connection import ConnectionRecord
from app.models.user import UserRecord
from app.parsers import meeting_transcript
from app.schemas.audit import AuditEventType
from app.services import documents
from app.services.ingest import log_event, rematch_for_po_numbers, save_extracted_deals


def people_of(session: Session, org_id: int) -> set[str]:
    """The names of everyone in this organisation.

    Used to tell the buyer's side from the supplier's in a transcript, which
    names speakers but not sides.
    """
    return {
        name.strip().lower()
        for name in session.scalars(
            select(UserRecord.full_name).where(UserRecord.org_id == org_id)
        )
        if name and name.strip()
    }


def sync_transcripts(
    session: Session,
    connection: ConnectionRecord,
    module,
    access_token: str,
    client: httpx.Client | None = None,
) -> dict:
    """Fetch transcripts since the last sync and extract the deals in them."""
    since = meeting_transcript.default_since(connection.last_sync_at, FIRST_SYNC_DAYS)

    fetched = module.fetch_transcripts(
        access_token, connection.external_id or "", client, since
    )

    our_people = people_of(session, connection.org_id)
    read, skipped, deals_found = [], [], 0
    touched_pos: set[str] = set()

    for item in fetched:
        transcript = meeting_transcript.build(item, _source(module), our_people)

        if not transcript.ok or transcript.po_number is None:
            skipped.append(item.source_file)
            continue

        # Keep the transcript itself, exactly as the platform gave it
        documents.store(
            session,
            connection.org_id,
            item.source_file,
            "transcript",
            meeting_transcript.as_file_bytes(item),
            po_number=transcript.po_number,
        )

        deals = extract_deals(transcript, meeting_transcript.raw_text(item))
        added = save_extracted_deals(session, connection.org_id, transcript, deals)

        deals_found += added
        read.append(item.source_file)
        touched_pos.add(transcript.po_number)

    rematched = rematch_for_po_numbers(session, connection.org_id, touched_pos)

    connection.status = "connected"
    connection.last_sync_at = datetime.now(timezone.utc)
    connection.last_sync_error = None
    connection.purchase_orders_synced = len(read)

    log_event(
        session,
        connection.org_id,
        AuditEventType.CONNECTOR_SYNCED,
        f"{module.DISPLAY_NAME} sync: {len(read)} transcript(s) read, "
        f"{deals_found} deal(s) found, {len(rematched)} invoice(s) re-checked.",
        details={
            "provider": connection.provider,
            "transcripts": str(len(read)),
            "skipped": str(len(skipped)),
            "deals": str(deals_found),
        },
    )
    session.commit()

    return {
        "transcripts": read,
        "skipped": skipped,
        "deals_found": deals_found,
        "rematched": rematched,
    }


def _source(module):
    """The SourceType that matches this provider."""
    from app.schemas.common import SourceType

    return {
        "zoom": SourceType.ZOOM,
        "teams": SourceType.TEAMS,
        "google_meet": SourceType.MEET,
    }.get(module.PROVIDER, SourceType.MEET)
