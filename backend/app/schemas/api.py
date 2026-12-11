"""Shapes the API sends back to the browser.

These exist because the domain schemas (app/schemas/invoice.py and friends)
describe what a *parser* read out of a file. A review screen needs more: the
database id, the match result, the matched PO, the deals behind it and which
decision the rules allow. Money stays a Decimal so it is serialised as a
JSON string, never a float.
"""

from datetime import date, datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.common import DealType, InvoiceStatus, ReasonCode, SourceType
from app.schemas.decision import DecisionAction


class InvoiceLineOut(BaseModel):
    """One row of the invoice table."""

    description: str
    quantity: int
    unit_price: Decimal
    amount: Decimal


class PurchaseOrderOut(BaseModel):
    """A purchase order as the ERP exported it."""

    po_number: str
    vendor: str
    item: str
    quantity: int
    unit_price: Decimal
    total_amount: Decimal
    status: str
    created_date: date
    uploaded_at: datetime | None = None


class DealOut(BaseModel):
    """A deal found in a transcript, plus what the rules make of it."""

    id: int
    po_number: str
    source: SourceType
    source_file: str
    meeting_at: datetime
    supplier_speaker: str
    quote: str
    deal_type: DealType
    amount: Decimal | None = None
    percent: Decimal | None = None
    delivered_quantity: int | None = None
    supplier_firm: bool
    buyer_accepted: bool
    buyer_quote: str | None = None
    confidence: float

    # Decided by app.rules.matching, not stored
    applicable: bool
    reason: str
    deduction: Decimal | None = None


class DecisionOut(BaseModel):
    """A decision already recorded against an invoice."""

    action: DecisionAction
    call_note: str
    signed_off: bool
    dispute_email: str | None = None
    from_status: InvoiceStatus
    expected_amount: Decimal | None = None
    variance: Decimal | None = None
    decided_by: str
    decided_at: datetime


class DecisionCreate(BaseModel):
    """What the review page posts.

    There is deliberately no `decided_by` here. Who decided is taken from the
    signed-in user, so nobody can record a decision under another name.
    """

    action: DecisionAction
    call_note: str
    signed_off: bool = False
    dispute_email: str | None = None


class InvoiceSummary(BaseModel):
    """One row of the review queue."""

    invoice_number: str
    vendor: str
    # An invoice may genuinely carry no purchase order number. The PO and
    # deal shapes above are defined by one, so they stay required.
    po_number: str | None = None
    # All nullable: an invoice whose PDF could not be read in full is kept
    # and shown with its gaps, rather than refused at the door. `missing`
    # names them in plain words for the review page.
    invoice_date: date | None = None
    due_date: date | None = None
    subtotal: Decimal | None = None
    tax: Decimal | None = None
    total_due: Decimal | None = None
    extraction_confidence: float
    missing: list[str] = []

    status: InvoiceStatus
    reason_code: ReasonCode | None = None
    expected_amount: Decimal | None = None
    variance: Decimal | None = None

    needs_signoff: bool
    has_decision: bool
    created_at: datetime | None = None


class BreakdownStep(BaseModel):
    """One line of the 'how we got to this number' explanation."""

    label: str
    amount: Decimal | None = None
    kind: str  # base | deduction | expected | billed | variance | note
    note: str | None = None


class SourceFileOut(BaseModel):
    """A file behind one of the numbers on the review page.

    `document_id` is None when the file was uploaded before documents were
    kept, or has since been removed: the name is still worth showing, and
    the page says plainly that the file itself is not there.
    """

    role: str          # invoice | purchase_order | transcript
    filename: str
    document_id: int | None = None
    content_type: str | None = None
    size_bytes: int | None = None


class InvoiceDetail(InvoiceSummary):
    """Everything the review page needs for one invoice."""

    payment_terms: str | None = None
    source_file: str
    lines: list[InvoiceLineOut] = []
    purchase_order: PurchaseOrderOut | None = None
    deals: list[DealOut] = []
    decision: DecisionOut | None = None
    allowed_action: DecisionAction | None = None
    breakdown: list[BreakdownStep] = []
    # The documents a reviewer can open to check the verdict themselves.
    # How many call transcripts were read for this order. Zero deals with a
    # call read means something different from zero deals with no call.
    calls_read: int = 0
    sources: list[SourceFileOut] = []


class AuditEventOut(BaseModel):
    """One line of the audit trail."""

    id: int
    event_type: str
    invoice_number: str | None = None
    po_number: str | None = None
    message: str
    actor: str
    details: dict = {}
    created_at: datetime


class FileReport(BaseModel):
    """What happened to one uploaded file."""

    filename: str
    kind: str      # purchase_orders | invoice | transcript | unknown
    ok: bool
    outcome: str   # saved | updated | duplicate | rejected | flagged | too_large
    message: str
    errors: list[str] = []
    warnings: list[str] = []
    invoice_number: str | None = None
    status: InvoiceStatus | None = None
    po_numbers: list[str] = []
    deals_found: int = 0


class UploadResponse(BaseModel):
    """The result of one upload, file by file."""

    reports: list[FileReport]
    invoices_touched: list[str] = []


class DashboardStats(BaseModel):
    """The figures row on the dashboard."""

    total_invoices: int
    # Every status with its org-wide count, so a paged queue can still show
    # truthful tab counts rather than counts of the loaded window
    by_status: dict[str, int] = {}
    overbilled: int
    pending_review: int
    verified: int
    resolved: int
    open_reviews: int
    purchase_orders: int
    deals: int
    total_billed: Decimal
    overbilled_amount: Decimal
    recovered_amount: Decimal


class DocumentOut(BaseModel):
    """One file kept as the evidence behind a number."""

    id: int
    filename: str
    kind: str
    content_type: str
    size_bytes: int
    invoice_number: str | None = None
    po_number: str | None = None
    uploaded_at: datetime | None = None
    uploaded_by: str | None = None


class BookMeetingRequest(BaseModel):
    """When to hold the meeting. Both fields have sensible defaults."""

    starts_at: datetime | None = Field(
        default=None, description="When the meeting starts. Defaults to five minutes from now."
    )
    minutes: int = Field(default=30, ge=5, le=480)


class MeetingOut(BaseModel):
    """A booked meeting, and the link to send the supplier."""

    po_number: str
    provider: str
    meeting_id: str
    topic: str
    join_url: str
    starts_at: datetime
    minutes: int

    # What the platform agreed to, which is not always what was asked for.
    auto_recording: str
    recording_note: str | None = None


class NewWatcherRequest(BaseModel):
    """Which computer this credential is for."""

    label: str = Field("", max_length=100, description="e.g. \"Reception laptop\"")


class WatcherOut(BaseModel):
    """A computer set up to send recordings in."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    label: str
    created_at: datetime
    # A watcher that has quietly stopped working looks exactly like a quiet
    # month of meetings. This is what tells them apart.
    last_used_at: datetime | None = None
    revoked_at: datetime | None = None


class WatcherSetUp(BaseModel):
    """What the setup step needs. The token is shown once and never again."""

    watcher: WatcherOut
    token: str
    buyer: str = Field("", description="Whose side the recordings are from")


class MeetingOut(BaseModel):
    """A call booked against an order, and the link the supplier is sent."""

    model_config = ConfigDict(from_attributes=True)

    po_number: str
    provider: str
    topic: str
    # What the manager sends the supplier. They need no account to join.
    join_url: str
    starts_at: datetime
    minutes: int
    # What the platform agreed to, not what was asked for: a free account
    # cannot record to the cloud, and says so only here.
    auto_recording: str
    created_at: datetime


class NewMeetingRequest(BaseModel):
    """When to hold the call. Both optional: the default is shortly from now."""

    starts_at: datetime | None = None
    minutes: int = Field(default=60, ge=10, le=480)
