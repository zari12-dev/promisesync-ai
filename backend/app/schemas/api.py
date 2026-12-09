"""Shapes the API sends back to the browser.

These exist because the domain schemas (app/schemas/invoice.py and friends)
describe what a *parser* read out of a file. A review screen needs more: the
database id, the match result, the matched PO, the deals behind it and which
decision the rules allow. Money stays a Decimal so it is serialised as a
JSON string, never a float.
"""

from datetime import date, datetime
from decimal import Decimal

from pydantic import BaseModel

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
    po_number: str
    invoice_date: date
    due_date: date
    subtotal: Decimal
    tax: Decimal
    total_due: Decimal
    extraction_confidence: float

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
