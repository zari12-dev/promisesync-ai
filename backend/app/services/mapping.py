"""Turns database rows into domain schemas and into API responses.

Two directions:

* `*_to_domain` rebuilds the pure schemas (Invoice, PurchaseOrder, Deal) so the
  rules in app/rules/matching.py can be run on saved data, unchanged.
* `*_out` builds the response models in app/schemas/api.py for the browser.

Thresholds are never re-stated here; every judgement comes from
app.rules.matching so the UI and the rules can never disagree.
"""

from dataclasses import dataclass
from decimal import Decimal

from app.models.audit_event import AuditEventRecord
from app.models.deal import DealRecord
from app.models.decision import DecisionRecord
from app.models.document import DocumentRecord
from app.models.invoice import InvoiceRecord
from app.models.purchase_order import PurchaseOrderRecord
from app.rules import matching
from app.schemas.api import (
    AuditEventOut,
    BreakdownStep,
    DealOut,
    DecisionOut,
    InvoiceDetail,
    InvoiceLineOut,
    InvoiceSummary,
    PurchaseOrderOut,
    SourceFileOut,
)
from app.schemas.common import DealType, InvoiceStatus, ReasonCode, SourceType
from app.schemas.deal import Deal
from app.schemas.invoice import Invoice, InvoiceLine
from app.schemas.purchase_order import PurchaseOrder, PurchaseOrderLine

ZERO = Decimal("0.00")


# ---------- database row -> domain schema ----------

def po_to_domain(rec: PurchaseOrderRecord) -> PurchaseOrder:
    return PurchaseOrder(
        po_number=rec.po_number,
        vendor=rec.vendor,
        item=rec.item,
        quantity=rec.quantity,
        unit_price=rec.unit_price,
        total_amount=rec.total_amount,
        status=rec.status,
        created_date=rec.created_date,
        lines=[
            PurchaseOrderLine(
                description=line.description,
                quantity=line.quantity,
                unit_price=line.unit_price,
                amount=line.amount,
            )
            for line in rec.lines
        ],
    )


def invoice_to_domain(rec: InvoiceRecord) -> Invoice:
    return Invoice(
        invoice_number=rec.invoice_number,
        vendor=rec.vendor,
        po_number=rec.po_number,
        invoice_date=rec.invoice_date,
        due_date=rec.due_date,
        lines=[
            InvoiceLine(
                description=line.description,
                quantity=line.quantity,
                unit_price=line.unit_price,
                amount=line.amount,
            )
            for line in rec.lines
        ],
        subtotal=rec.subtotal,
        tax=rec.tax,
        total_due=rec.total_due,
        payment_terms=rec.payment_terms,
        source_file=rec.source_file,
        extraction_confidence=rec.extraction_confidence,
        missing=rec.missing.split("\n") if rec.missing else [],
    )


def deal_to_domain(rec: DealRecord) -> Deal:
    return Deal(
        po_number=rec.po_number,
        source=SourceType(rec.source),
        source_file=rec.source_file,
        meeting_at=rec.meeting_at,
        supplier_speaker=rec.supplier_speaker,
        quote=rec.quote,
        deal_type=DealType(rec.deal_type),
        amount=rec.amount,
        percent=rec.percent,
        delivered_quantity=rec.delivered_quantity,
        supplier_firm=rec.supplier_firm,
        buyer_accepted=rec.buyer_accepted,
        buyer_quote=rec.buyer_quote,
        confidence=rec.confidence,
    )


@dataclass
class _SignoffView:
    """The two fields matching.needs_signoff reads.

    Used so a queue of 200 invoices does not have to load every invoice line
    just to answer "does this need sign-off?". The threshold still lives only
    in app.rules.matching.
    """

    total_due: Decimal | None
    extraction_confidence: float


def row_needs_signoff(rec: InvoiceRecord) -> bool:
    return matching.needs_signoff(
        _SignoffView(total_due=rec.total_due, extraction_confidence=rec.extraction_confidence)
    )


# ---------- database row -> API response ----------

def po_out(rec: PurchaseOrderRecord) -> PurchaseOrderOut:
    return PurchaseOrderOut(
        po_number=rec.po_number,
        vendor=rec.vendor,
        item=rec.item,
        quantity=rec.quantity,
        unit_price=rec.unit_price,
        total_amount=rec.total_amount,
        status=rec.status,
        created_date=rec.created_date,
        uploaded_at=rec.uploaded_at,
    )


def _deduction_or_none(deal: Deal, po: PurchaseOrder | None) -> Decimal | None:
    """The deduction, or None when it cannot be priced without guessing."""
    if po is None:
        return None
    try:
        return matching.deal_deduction(deal, po)
    except matching.AmbiguousDeal:
        return None


def why_not_applicable(deal: Deal) -> str:
    """Plain English for the review page: did this deal count, and why not."""
    if matching.deal_is_applicable(deal):
        return "Firm, accepted by the buyer and read with high confidence — counted."
    reasons = []
    if not deal.supplier_firm:
        reasons.append("the supplier hedged, so it is not a firm offer")
    if not deal.buyer_accepted:
        reasons.append("the buyer never accepted it")
    if deal.confidence < matching.MIN_CONFIDENCE:
        reasons.append(f"confidence is below {matching.MIN_CONFIDENCE:.0%}")
    return "Not counted: " + "; ".join(reasons) + "."


def deal_out(rec: DealRecord, po: PurchaseOrder | None) -> DealOut:
    deal = deal_to_domain(rec)
    ambiguous = po is not None and not matching.deal_is_computable(deal, po)
    return DealOut(
        id=rec.id,
        po_number=rec.po_number,
        source=SourceType(rec.source),
        source_file=rec.source_file,
        meeting_at=rec.meeting_at,
        supplier_speaker=rec.supplier_speaker,
        quote=rec.quote,
        deal_type=DealType(rec.deal_type),
        amount=rec.amount,
        percent=rec.percent,
        delivered_quantity=rec.delivered_quantity,
        supplier_firm=rec.supplier_firm,
        buyer_accepted=rec.buyer_accepted,
        buyer_quote=rec.buyer_quote,
        confidence=rec.confidence,
        applicable=matching.deal_is_applicable(deal),
        reason=(
            f"Counted, but it cannot be priced: {po.po_number} has "
            f"{len(po.lines)} lines and the shortfall does not say which one. "
            "A person has to decide."
            if ambiguous and matching.deal_is_applicable(deal)
            else why_not_applicable(deal)
        ),
        deduction=_deduction_or_none(deal, po),
    )


def decision_out(rec: DecisionRecord) -> DecisionOut:
    return DecisionOut(
        action=rec.action,
        call_note=rec.call_note,
        signed_off=rec.signed_off,
        dispute_email=rec.dispute_email,
        from_status=InvoiceStatus(rec.from_status),
        expected_amount=rec.expected_amount,
        variance=rec.variance,
        decided_by=rec.decided_by,
        decided_at=rec.decided_at,
    )


def audit_out(rec: AuditEventRecord) -> AuditEventOut:
    return AuditEventOut(
        id=rec.id,
        event_type=rec.event_type,
        invoice_number=rec.invoice_number,
        po_number=rec.po_number,
        message=rec.message,
        actor=rec.actor,
        details=rec.details or {},
        created_at=rec.created_at,
    )


def invoice_summary(rec: InvoiceRecord, has_decision: bool) -> InvoiceSummary:
    return InvoiceSummary(
        invoice_number=rec.invoice_number,
        vendor=rec.vendor,
        po_number=rec.po_number,
        invoice_date=rec.invoice_date,
        due_date=rec.due_date,
        subtotal=rec.subtotal,
        tax=rec.tax,
        total_due=rec.total_due,
        extraction_confidence=rec.extraction_confidence,
        missing=rec.missing.split("\n") if rec.missing else [],
        status=InvoiceStatus(rec.status),
        reason_code=ReasonCode(rec.reason_code) if rec.reason_code else None,
        expected_amount=rec.expected_amount,
        variance=rec.variance,
        needs_signoff=row_needs_signoff(rec),
        has_decision=has_decision,
        created_at=rec.created_at,
    )


def deal_label(deal: Deal, po: PurchaseOrder) -> str:
    """How one deduction reads on the review page."""
    if deal.deal_type == DealType.CREDIT:
        return f"Credit agreed on the {deal.source.value} call"
    if deal.deal_type == DealType.PERCENT_DISCOUNT:
        return f"{deal.percent:g}% discount agreed on the {deal.source.value} call"
    missing = max(po.quantity - (deal.delivered_quantity or 0), 0)
    return (
        f"{missing} of {po.quantity} units not delivered "
        f"({missing} x {po.unit_price})"
    )


def build_breakdown(
    rec: InvoiceRecord, po: PurchaseOrder | None, deals: list[Deal]
) -> list[BreakdownStep]:
    """The arithmetic behind the status, step by step, for the reviewer."""
    if po is None:
        return [
            BreakdownStep(
                label=f"No purchase order found for {rec.po_number}",
                kind="note",
                note="Nothing to compare the invoice against, so a person must check it.",
            ),
            BreakdownStep(label="Invoice total", amount=rec.total_due, kind="billed"),
        ]

    steps = [
        BreakdownStep(label=f"{po.po_number} order total", amount=po.total_amount, kind="base")
    ]

    for deal in deals:
        if not matching.deal_is_applicable(deal):
            continue
        if not matching.deal_is_computable(deal, po):
            steps.append(
                BreakdownStep(
                    label=deal_label(deal, po),
                    kind="note",
                    note=(
                        f"This order has {len(po.lines)} lines and the shortfall does "
                        "not say which one it refers to, so it cannot be priced here. "
                        "The invoice is held for review rather than given a figure "
                        "that would be a guess."
                    ),
                )
            )
            continue
        steps.append(
            BreakdownStep(
                label=deal_label(deal, po),
                amount=-matching.deal_deduction(deal, po),
                kind="deduction",
                note=deal.quote,
            )
        )

    expected = matching.expected_amount(po, deals)
    diff = matching.variance(rec.total_due, expected)

    steps.append(BreakdownStep(label="Expected amount", amount=expected, kind="expected"))
    steps.append(BreakdownStep(label="Invoice total", amount=rec.total_due, kind="billed"))

    if diff > 0:
        label, note = "Overbilled by", "The supplier billed more than was agreed."
    elif diff < 0:
        label, note = "Underbilled by", "The supplier billed less than was agreed."
    else:
        label, note = "No difference", "The invoice matches what was agreed."
    steps.append(BreakdownStep(label=label, amount=diff, kind="variance", note=note))

    return steps


def source_files(
    rec: InvoiceRecord,
    po_rec: PurchaseOrderRecord | None,
    deal_recs: list[DealRecord],
    documents: dict[str, DocumentRecord],
    calls_read: list[DocumentRecord] | None = None,
) -> list[SourceFileOut]:
    """The files behind the verdict, in the order a reviewer would open them.

    A reviewer asked to trust "the supplier agreed to a $50 credit" should be
    able to read the sentence in the transcript themselves. Quoting it is not
    the same as showing it: a quote is our word for what the file says.

    Names come from the records, which always have them; the document is
    looked up by name and may be missing, which the caller reports rather
    than hides.
    """
    wanted: list[tuple[str, str]] = []
    if rec.source_file:
        wanted.append(("invoice", rec.source_file))
    if po_rec is not None and po_rec.source_file:
        wanted.append(("purchase_order", po_rec.source_file))
    for deal in deal_recs:
        if deal.source_file:
            wanted.append(("transcript", deal.source_file))
    # A call that promised nothing is still evidence, and the most easily
    # misread kind: without it the page cannot say whether no deal means
    # "nobody spoke to this supplier" or "we read the call and it contained
    # no promise". Those are different findings, and only one of them is
    # reassuring.
    for doc in calls_read or []:
        if doc.filename:
            wanted.append(("transcript", doc.filename))

    by_name = {d.filename: d for d in (calls_read or [])}
    out: list[SourceFileOut] = []
    seen: set[tuple[str, str]] = set()
    for role, filename in wanted:
        # One transcript often carries several deals; show the file once.
        if (role, filename) in seen:
            continue
        seen.add((role, filename))
        doc = documents.get(filename) or by_name.get(filename)
        out.append(
            SourceFileOut(
                role=role,
                filename=filename,
                document_id=doc.id if doc else None,
                content_type=doc.content_type if doc else None,
                size_bytes=doc.size_bytes if doc else None,
            )
        )
    return out


def invoice_detail(
    rec: InvoiceRecord,
    po_rec: PurchaseOrderRecord | None,
    deal_recs: list[DealRecord],
    documents: dict[str, DocumentRecord] | None = None,
    calls_read: list[DocumentRecord] | None = None,
) -> InvoiceDetail:
    po = po_to_domain(po_rec) if po_rec is not None else None
    deals = [deal_to_domain(d) for d in deal_recs]
    status = InvoiceStatus(rec.status)

    return InvoiceDetail(
        **invoice_summary(rec, has_decision=rec.decision is not None).model_dump(),
        payment_terms=rec.payment_terms,
        source_file=rec.source_file,
        lines=[
            InvoiceLineOut(
                description=line.description,
                quantity=line.quantity,
                unit_price=line.unit_price,
                amount=line.amount,
            )
            for line in rec.lines
        ],
        purchase_order=po_out(po_rec) if po_rec is not None else None,
        deals=[deal_out(d, po) for d in deal_recs],
        decision=decision_out(rec.decision) if rec.decision is not None else None,
        allowed_action=matching.allowed_action(status),
        breakdown=build_breakdown(rec, po, deals),
        calls_read=len(calls_read or []),
        sources=source_files(rec, po_rec, deal_recs, documents or {}, calls_read),
    )
