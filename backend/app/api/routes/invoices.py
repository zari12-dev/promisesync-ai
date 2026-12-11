"""The review queue: list invoices, open one, record a decision."""

from fastapi import APIRouter, Depends, Query, Response
from fastapi.responses import HTMLResponse
from sqlalchemy import or_, select
from sqlalchemy.orm import Session, selectinload

from app.api.deps import current_user
from app.api import paging
from app.api.errors import ERROR_RESPONSES, api_error
from app.core.database import get_session
from app.models.audit_event import AuditEventRecord
from app.models.deal import DealRecord
from app.models.document import DocumentRecord
from app.models.decision import DecisionRecord
from app.models.invoice import InvoiceRecord
from app.models.purchase_order import PurchaseOrderRecord
from app.models.user import UserRecord
from app.rules import matching
from app.schemas.api import DecisionCreate, DocumentOut, InvoiceDetail, InvoiceSummary
from app.schemas.audit import AuditEventType
from app.schemas.common import InvoiceStatus
from app.services import documents, mapping, proof
from app.services.ingest import log_event

router = APIRouter(
    prefix="/invoices",
    tags=["invoices"],
    responses=ERROR_RESPONSES,
    dependencies=[Depends(current_user)],
)

# Worst first: the queue should open on what needs attention
STATUS_ORDER = {
    InvoiceStatus.OVERBILLED.value: 0,
    InvoiceStatus.PENDING_REVIEW.value: 1,
    InvoiceStatus.VERIFIED.value: 2,
    InvoiceStatus.RESOLVED.value: 3,
}


def _load(session: Session, org_id: int, invoice_number: str) -> InvoiceRecord:
    """This organisation's invoice, or 404. Never another organisation's."""
    record = session.scalar(
        select(InvoiceRecord)
        .where(
            InvoiceRecord.org_id == org_id,
            InvoiceRecord.invoice_number == invoice_number,
        )
        .options(selectinload(InvoiceRecord.lines), selectinload(InvoiceRecord.decision))
    )
    if record is None:
        raise api_error(404, "INVOICE_NOT_FOUND", f"No invoice called {invoice_number}.")
    return record


@router.get("", response_model=list[InvoiceSummary])
def list_invoices(
    status: InvoiceStatus | None = Query(default=None, description="Filter by status"),
    q: str | None = Query(default=None, description="Search invoice, vendor or PO"),
    limit: int = paging.limit_param(),
    offset: int = paging.offset_param(),
    response: Response = None,  # noqa: B008 — FastAPI fills this in
    session: Session = Depends(get_session),
    user: UserRecord = Depends(current_user),
) -> list[InvoiceSummary]:
    """Every invoice in your organisation, worst status first."""
    statement = (
        select(InvoiceRecord)
        .where(InvoiceRecord.org_id == user.org_id)
        .options(selectinload(InvoiceRecord.decision))
    )

    if status is not None:
        statement = statement.where(InvoiceRecord.status == status.value)

    if q:
        like = f"%{q.strip()}%"
        statement = statement.where(
            or_(
                InvoiceRecord.invoice_number.ilike(like),
                InvoiceRecord.vendor.ilike(like),
                InvoiceRecord.po_number.ilike(like),
            )
        )

    records = list(session.scalars(statement))
    # Sorted in Python because "worst status first" is the product's order, not
    # one the database knows; the window is applied after
    records.sort(key=lambda r: (STATUS_ORDER.get(r.status, 9), r.due_date, r.invoice_number))

    total = len(records)
    page = records[offset : offset + limit]
    if response is not None:
        paging.describe(response, total, limit, offset, len(page))

    return [mapping.invoice_summary(r, r.decision is not None) for r in page]


@router.get("/{invoice_number}", response_model=InvoiceDetail)
def get_invoice(
    invoice_number: str,
    session: Session = Depends(get_session),
    user: UserRecord = Depends(current_user),
) -> InvoiceDetail:
    """One invoice with its PO, its deals and the arithmetic behind its status."""
    record = _load(session, user.org_id, invoice_number)

    # With no PO number there is nothing to look up. Skipping also avoids
    # `== None` compiling to `IS NULL`; today no purchase order or deal has a
    # null number so nothing could match, but the day one does, the failure
    # would be silent and would pair an invoice with a stranger's order.
    po_record = None
    deal_records: list[DealRecord] = []
    if record.po_number:
        po_record = session.scalar(
            select(PurchaseOrderRecord).where(
                PurchaseOrderRecord.org_id == user.org_id,
                PurchaseOrderRecord.po_number == record.po_number,
            )
        )
        deal_records = list(
            session.scalars(
                select(DealRecord)
                .where(
                    DealRecord.org_id == user.org_id,
                    DealRecord.po_number == record.po_number,
                )
                .order_by(DealRecord.meeting_at, DealRecord.id)
            )
        )
    # The files behind the numbers, looked up by name in one query rather
    # than one per deal.
    wanted = {record.source_file}
    if po_record is not None and po_record.source_file:
        wanted.add(po_record.source_file)
    wanted.update(d.source_file for d in deal_records if d.source_file)
    docs = {
        d.filename: d
        for d in session.scalars(
            select(DocumentRecord).where(
                DocumentRecord.org_id == user.org_id,
                DocumentRecord.filename.in_(wanted),
            )
        )
    }

    # Every call read for this order, whether or not it promised anything.
    # A reviewer told "no deals" needs to know if that is because nobody
    # spoke to the supplier or because the call was read and held nothing.
    calls_read = list(
        session.scalars(
            select(DocumentRecord)
            .where(
                DocumentRecord.org_id == user.org_id,
                DocumentRecord.kind == "transcript",
                DocumentRecord.po_number == record.po_number,
            )
            .order_by(DocumentRecord.uploaded_at, DocumentRecord.id)
        )
    )
    return mapping.invoice_detail(record, po_record, deal_records, docs, calls_read)


@router.post("/{invoice_number}/decision", response_model=InvoiceDetail)
def record_decision(
    invoice_number: str,
    body: DecisionCreate,
    session: Session = Depends(get_session),
    user: UserRecord = Depends(current_user),
) -> InvoiceDetail:
    """Record the reviewer's decision. One per invoice, and it is final."""
    record = _load(session, user.org_id, invoice_number)

    if record.decision is not None:
        raise api_error(
            409,
            "DECISION_EXISTS",
            f"{invoice_number} was already decided by {record.decision.decided_by}.",
        )

    from_status = InvoiceStatus(record.status)
    allowed = matching.allowed_action(from_status)

    if allowed is None:
        raise api_error(
            409,
            "NO_DECISION_NEEDED",
            f"{invoice_number} is {from_status.value} — no decision is needed.",
        )

    if body.action != allowed:
        raise api_error(
            422,
            "ACTION_NOT_ALLOWED",
            f"A {from_status.value} invoice only allows '{allowed.value}'.",
        )

    if not matching.call_note_is_valid(body.call_note):
        raise api_error(
            422,
            "CALL_NOTE_TOO_SHORT",
            f"The call note needs at least {matching.MIN_CALL_NOTE} characters.",
        )

    if mapping.row_needs_signoff(record) and not body.signed_off:
        raise api_error(
            422,
            "SIGNOFF_REQUIRED",
            f"Sign-off is required above {matching.SIGNOFF_AMOUNT} "
            f"or below {matching.MIN_CONFIDENCE:.0%} confidence.",
        )

    # Taken from the signed-in user, never from the request body: a reviewer
    # must not be able to record a decision under someone else's name.
    decided_by = user.full_name

    session.add(
        DecisionRecord(
            org_id=user.org_id,
            invoice_id=record.id,
            action=body.action.value,
            call_note=body.call_note.strip(),
            signed_off=body.signed_off,
            dispute_email=(body.dispute_email or "").strip() or None,
            from_status=from_status.value,
            expected_amount=record.expected_amount,
            variance=record.variance,
            decided_by=decided_by,
            decided_by_user_id=user.id,
        )
    )

    record.status = InvoiceStatus.RESOLVED.value

    log_event(
        session,
        user.org_id,
        AuditEventType.DECISION_RECORDED,
        f"{decided_by} chose {body.action.value.replace('_', ' ')} for {invoice_number}.",
        invoice_number=invoice_number,
        po_number=record.po_number,
        actor=decided_by,
        details={
            "action": body.action.value,
            "call_note": body.call_note.strip(),
            "signed_off": str(body.signed_off),
            "from_status": from_status.value,
            "variance": str(record.variance or ""),
        },
    )
    log_event(
        session,
        user.org_id,
        AuditEventType.STATUS_CHANGED,
        f"{invoice_number} moved from {from_status.value} to resolved.",
        invoice_number=invoice_number,
        po_number=record.po_number,
        actor=decided_by,
        details={"from": from_status.value, "to": InvoiceStatus.RESOLVED.value},
    )

    session.commit()

    # The invoice was loaded before the decision existed, and this session keeps
    # objects alive after a commit (expire_on_commit=False). Without expiring
    # them, re-reading returns the same instance with `decision` still empty and
    # the review page is told no decision was recorded.
    session.expire_all()

    return get_invoice(invoice_number, session, user)


def _proof_for(
    invoice_number: str, session: Session, user: UserRecord
) -> tuple[dict, list[dict], InvoiceRecord]:
    """Build the proof and record that it was produced."""
    record = _load(session, user.org_id, invoice_number)
    detail = get_invoice(invoice_number, session, user)

    events = list(
        session.scalars(
            select(AuditEventRecord)
            .where(
                AuditEventRecord.org_id == user.org_id,
                AuditEventRecord.invoice_number == invoice_number,
            )
            .order_by(AuditEventRecord.created_at, AuditEventRecord.id)
        )
    )
    trail = [mapping.audit_out(e).model_dump(mode="json") for e in events]

    document = proof.build(session, record, detail, generated_by=user.full_name)

    log_event(
        session,
        user.org_id,
        AuditEventType.AUDIT_PROOF_GENERATED,
        f"Audit proof generated for {invoice_number}.",
        invoice_number=invoice_number,
        po_number=record.po_number,
        actor=user.full_name,
        details={"documents": str(len(document["documents"]))},
    )
    session.commit()
    return document, trail, record


@router.get("/{invoice_number}/proof")
def proof_json(
    invoice_number: str,
    session: Session = Depends(get_session),
    user: UserRecord = Depends(current_user),
) -> dict:
    """Everything behind this invoice, as data."""
    document, trail, _ = _proof_for(invoice_number, session, user)
    document["audit_trail"] = trail
    return document


@router.get("/{invoice_number}/proof.html", response_class=HTMLResponse)
def proof_html(
    invoice_number: str,
    session: Session = Depends(get_session),
    user: UserRecord = Depends(current_user),
) -> HTMLResponse:
    """The same proof as one self-contained page, ready to print or archive."""
    document, trail, _ = _proof_for(invoice_number, session, user)
    return HTMLResponse(
        content=proof.to_html(document, trail),
        headers={
            "Content-Disposition":
                f'inline; filename="audit-proof-{invoice_number}.html"'
        },
    )


@router.get("/{invoice_number}/documents", response_model=list[DocumentOut])
def invoice_documents(
    invoice_number: str,
    session: Session = Depends(get_session),
    user: UserRecord = Depends(current_user),
) -> list[DocumentOut]:
    """The files this invoice was read from."""
    _load(session, user.org_id, invoice_number)
    from app.api.routes.documents import as_document_out

    return [
        as_document_out(d)
        for d in documents.for_invoice(session, user.org_id, invoice_number)
    ]
