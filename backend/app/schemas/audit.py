from datetime import datetime
from enum import Enum

from pydantic import BaseModel, Field


class AuditEventType(str, Enum):
    """Every kind of event the audit trail records."""

    DOCUMENT_UPLOADED = "DOCUMENT_UPLOADED"
    DEAL_EXTRACTED = "DEAL_EXTRACTED"
    MATCH_COMPUTED = "MATCH_COMPUTED"
    DECISION_RECORDED = "DECISION_RECORDED"
    STATUS_CHANGED = "STATUS_CHANGED"
    AUDIT_PROOF_GENERATED = "AUDIT_PROOF_GENERATED"
    CONNECTOR_CONNECTED = "CONNECTOR_CONNECTED"
    CONNECTOR_SYNCED = "CONNECTOR_SYNCED"
    MEETING_BOOKED = "MEETING_BOOKED"
    ORGANISATION_OPENED = "ORGANISATION_OPENED"
    ORGANISATION_CLOSED = "ORGANISATION_CLOSED"


class AuditEvent(BaseModel):
    """One line in the audit trail. Events are only added, never edited."""

    event_type: AuditEventType
    invoice_number: str | None = None
    po_number: str | None = None
    message: str = Field(min_length=1)
    actor: str = "system"
    created_at: datetime
    details: dict[str, str] = Field(default_factory=dict)