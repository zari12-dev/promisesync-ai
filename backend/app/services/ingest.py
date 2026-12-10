"""Saving uploaded files, and keeping each invoice's match result current.

The parsers and the rules are used exactly as they are. Nothing here decides
business logic; it only reads files through the existing parsers, writes rows,
and asks app.rules.matching for the verdict.
"""

import hashlib

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.extraction import find_deals
from app.models.audit_event import AuditEventRecord
from app.models.deal import DealRecord
from app.models.invoice import InvoiceLineRecord, InvoiceRecord
from app.models.purchase_order import PurchaseOrderLineRecord, PurchaseOrderRecord
from app.parsers.email_thread import parse_email_thread
from app.parsers.invoice_pdf import parse_invoice_pdf
from app.parsers.po_csv import parse_po_csv
from app.parsers.transcript import parse_transcript
from app.rules import matching
from app.schemas.api import FileReport, UploadResponse
from app.schemas.audit import AuditEventType
from app.schemas.common import InvoiceStatus
from app.services import documents
from app.services.mapping import deal_to_domain, invoice_to_domain, po_to_domain

# Files are handled in this order whatever order they arrive in, so that
# purchase orders and deals are already saved before any invoice is matched.
KIND_ORDER = {"purchase_orders": 0, "transcript": 1, "email": 1, "invoice": 2, "unknown": 3}


def kind_of(filename: str) -> str:
    """Which parser a file belongs to, from its extension."""
    lower = filename.lower()
    if lower.endswith(".csv"):
        return "purchase_orders"
    if lower.endswith(".vtt"):
        return "transcript"
    if lower.endswith(".eml"):
        return "email"
    if lower.endswith(".pdf"):
        return "invoice"
    return "unknown"


def log_event(
    session: Session,
    org_id: int,
    event_type: AuditEventType,
    message: str,
    *,
    invoice_number: str | None = None,
    po_number: str | None = None,
    actor: str = "system",
    details: dict[str, str] | None = None,
) -> None:
    """Add one line to the audit trail. Rows are only ever added."""
    session.add(
        AuditEventRecord(
            org_id=org_id,
            event_type=event_type.value,
            invoice_number=invoice_number,
            po_number=po_number,
            message=message,
            actor=actor,
            details=details or {},
        )
    )


# ---------- purchase orders ----------

def upsert_purchase_orders(
    session: Session, org_id: int, orders: list, source_file: str | None = None
) -> tuple[list[str], list[str]]:
    """Save purchase orders for one organisation, updating any already held.

    Shared by the CSV upload and by the ERP connectors, so a purchase order
    means the same thing however it arrived. Returns the numbers saved and the
    numbers updated.

    `source_file` is the export a row came out of, so the review page can
    show it. A connector has none — the row came over an API, and claiming a
    file that does not exist would be worse than showing nothing.
    """
    saved: list[str] = []
    updated: list[str] = []

    for po in orders:
        existing = session.scalar(
            select(PurchaseOrderRecord).where(
                PurchaseOrderRecord.org_id == org_id,
                PurchaseOrderRecord.po_number == po.po_number,
            )
        )
        if existing is None:
            existing = PurchaseOrderRecord(org_id=org_id, po_number=po.po_number)
            session.add(existing)
            saved.append(po.po_number)
        else:
            updated.append(po.po_number)

        existing.vendor = po.vendor
        existing.item = po.item
        existing.quantity = po.quantity
        existing.unit_price = po.unit_price
        existing.total_amount = po.total_amount
        existing.status = po.status
        existing.created_date = po.created_date
        existing.source_file = source_file

        # Replace the lines outright: a re-sync is the authority on them
        existing.lines.clear()
        for number, line in enumerate(po.lines, start=1):
            existing.lines.append(
                PurchaseOrderLineRecord(
                    line_number=number,
                    description=line.description,
                    quantity=line.quantity,
                    unit_price=line.unit_price,
                    amount=line.amount,
                )
            )

    session.flush()
    return saved, updated


def save_purchase_orders(
    session: Session, org_id: int, content: bytes, filename: str
) -> FileReport:
    """Read an ERP CSV export and save every row. Existing POs are updated."""
    result = parse_po_csv(content)

    if not result.ok:
        return FileReport(
            filename=filename,
            kind="purchase_orders",
            ok=False,
            outcome="rejected",
            message="The file was not saved because it has errors.",
            errors=result.errors,
        )

    saved, updated = upsert_purchase_orders(
        session, org_id, result.purchase_orders, source_file=filename
    )
    numbers = saved + updated
    log_event(
        session,
        org_id,
        AuditEventType.DOCUMENT_UPLOADED,
        f"Purchase order export {filename} read: {len(saved)} new, {len(updated)} updated.",
        details={"file": filename, "po_numbers": ", ".join(numbers)},
    )

    return FileReport(
        filename=filename,
        kind="purchase_orders",
        ok=True,
        outcome="updated" if updated and not saved else "saved",
        message=f"{len(saved)} new purchase order(s), {len(updated)} updated.",
        po_numbers=numbers,
    )


# ---------- transcripts and the deals inside them ----------

def save_extracted_deals(session: Session, org_id: int, transcript, deals: list) -> int:
    """Save deals found in a transcript, skipping ones already held.

    Shared by the upload path and by the Zoom, Teams and Meet connectors, so a
    promise is stored and audited identically however it reached us. The unique
    constraint on (org, source file, type, quote) is what makes re-syncing the
    same meeting harmless.
    """
    added = 0

    for deal in deals:
        already = session.scalar(
            select(DealRecord).where(
                DealRecord.org_id == org_id,
                DealRecord.source_file == deal.source_file,
                DealRecord.deal_type == deal.deal_type.value,
                DealRecord.quote == deal.quote,
            )
        )
        if already is not None:
            continue

        session.add(
            DealRecord(
                org_id=org_id,
                po_number=deal.po_number,
                source=deal.source.value,
                source_file=deal.source_file,
                meeting_at=deal.meeting_at,
                supplier_speaker=deal.supplier_speaker,
                quote=deal.quote,
                deal_type=deal.deal_type.value,
                amount=deal.amount,
                percent=deal.percent,
                delivered_quantity=deal.delivered_quantity,
                supplier_firm=deal.supplier_firm,
                buyer_accepted=deal.buyer_accepted,
                buyer_quote=deal.buyer_quote,
                confidence=deal.confidence,
            )
        )
        added += 1

        log_event(
            session,
            org_id,
            AuditEventType.DEAL_EXTRACTED,
            f"{deal.deal_type.value.replace('_', ' ').title()} found in "
            f"{deal.source_file}, said by {deal.supplier_speaker}.",
            po_number=deal.po_number,
            details={
                "quote": deal.quote,
                "deal_type": deal.deal_type.value,
                "supplier_firm": str(deal.supplier_firm),
                "buyer_accepted": str(deal.buyer_accepted),
                "confidence": f"{deal.confidence:.2f}",
            },
        )

    session.flush()
    return added


def save_email_deals(
    session: Session, org_id: int, content: bytes, filename: str, org_domain: str = ""
) -> FileReport:
    """Read an email and save the deals promised in it.

    The email is turned into the same shape as a call transcript, so the deal
    extractor and the matching rules are the ones already in use — a promise
    means the same thing whether it was said on a call or written down.
    """
    return save_deals(
        session,
        org_id,
        content,
        filename,
        transcript=parse_email_thread(content, filename, org_domain),
        kind="email",
    )


def save_deals(
    session: Session,
    org_id: int,
    content: bytes,
    filename: str,
    transcript=None,
    kind: str = "transcript",
) -> FileReport:
    """Read a Teams or Zoom transcript and save the deals found in it."""
    transcript = transcript if transcript is not None else parse_transcript(content, filename)
    if not transcript.ok:
        return FileReport(
            filename=filename,
            kind=kind,
            ok=False,
            outcome="rejected",
            message="The transcript could not be read.",
            errors=transcript.errors,
        )

    raw_text = content.decode("utf-8-sig", errors="replace")
    deals = find_deals(transcript, raw_text)

    if transcript.po_number is None:
        return FileReport(
            filename=filename,
            kind=kind,
            ok=False,
            outcome="rejected",
            message="No PO number was mentioned in the call or in the file name.",
            errors=["Cannot attach deals to a purchase order without a PO number"],
        )

    added = save_extracted_deals(session, org_id, transcript, deals)

    session.flush()
    log_event(
        session,
        org_id,
        AuditEventType.DOCUMENT_UPLOADED,
        f"Transcript {filename} read ({transcript.source.value} call, "
        f"{len(transcript.lines)} lines).",
        po_number=transcript.po_number,
        details={"file": filename, "deals_found": str(len(deals)), "deals_saved": str(added)},
    )

    skipped = len(deals) - added
    message = f"{added} deal(s) saved for {transcript.po_number}."
    if skipped:
        message += f" {skipped} already on file."
    if not deals:
        message = f"No deals found in this {transcript.source.value} call."

    return FileReport(
        filename=filename,
        kind=kind,
        ok=True,
        outcome="saved" if added else "duplicate" if deals else "saved",
        message=message,
        po_numbers=[transcript.po_number],
        deals_found=len(deals),
    )


# ---------- invoices ----------

def save_invoice(session: Session, org_id: int, content: bytes, filename: str) -> FileReport:
    """Read a supplier PDF invoice and save it with its lines."""
    result = parse_invoice_pdf(content, filename)

    if result.flagged and result.invoice is None:
        return FileReport(
            filename=filename,
            kind="invoice",
            ok=False,
            outcome="flagged",
            message="Kept for a person to look at: this PDF has no text to read.",
            warnings=result.warnings,
        )

    if not result.ok:
        return FileReport(
            filename=filename,
            kind="invoice",
            ok=False,
            outcome="rejected",
            message="The invoice could not be read.",
            errors=result.errors,
            warnings=result.warnings,
        )

    invoice = result.invoice
    file_hash = hashlib.sha256(content).hexdigest()

    same_file = session.scalar(
        select(InvoiceRecord).where(
            InvoiceRecord.org_id == org_id, InvoiceRecord.file_hash == file_hash
        )
    )
    if same_file is not None:
        return FileReport(
            filename=filename,
            kind="invoice",
            ok=True,
            outcome="duplicate",
            message=f"This exact file is already on file as {same_file.invoice_number}.",
            invoice_number=same_file.invoice_number,
            status=InvoiceStatus(same_file.status),
            po_numbers=[same_file.po_number] if same_file.po_number else [],
        )

    record = session.scalar(
        select(InvoiceRecord).where(
            InvoiceRecord.org_id == org_id,
            InvoiceRecord.invoice_number == invoice.invoice_number,
        )
    )
    replaced = record is not None

    if replaced and record.status == InvoiceStatus.RESOLVED.value:
        return FileReport(
            filename=filename,
            kind="invoice",
            ok=False,
            outcome="rejected",
            message=f"{record.invoice_number} is already resolved; a decision is final.",
            errors=["A resolved invoice cannot be replaced by a new upload"],
            invoice_number=record.invoice_number,
            status=InvoiceStatus.RESOLVED,
        )

    if record is None:
        record = InvoiceRecord(org_id=org_id, invoice_number=invoice.invoice_number)
        session.add(record)

    record.vendor = invoice.vendor
    record.po_number = invoice.po_number
    record.invoice_date = invoice.invoice_date
    record.due_date = invoice.due_date
    record.subtotal = invoice.subtotal
    record.tax = invoice.tax
    record.total_due = invoice.total_due
    record.payment_terms = invoice.payment_terms
    record.source_file = invoice.source_file
    record.file_hash = file_hash
    record.extraction_confidence = invoice.extraction_confidence
    # Stored as plain lines so the audit trail reads as it was written.
    record.missing = "\n".join(invoice.missing) if invoice.missing else None
    record.status = InvoiceStatus.PENDING_REVIEW.value
    record.reason_code = None
    record.expected_amount = None
    record.variance = None

    record.lines.clear()
    for line in invoice.lines:
        record.lines.append(
            InvoiceLineRecord(
                description=line.description,
                quantity=line.quantity,
                unit_price=line.unit_price,
                amount=line.amount,
            )
        )

    session.flush()
    log_event(
        session,
        org_id,
        AuditEventType.DOCUMENT_UPLOADED,
        f"Invoice {invoice.invoice_number} read from {filename}"
        + (" (replacing the earlier upload)." if replaced else "."),
        invoice_number=invoice.invoice_number,
        po_number=invoice.po_number,
        details={
            "file": filename,
            "total_due": str(invoice.total_due),
            "extraction_confidence": f"{invoice.extraction_confidence:.2f}",
        },
    )

    return FileReport(
        filename=filename,
        kind="invoice",
        ok=True,
        outcome="updated" if replaced else "saved",
        message=(
            f"Invoice {invoice.invoice_number} saved against {invoice.po_number}."
            if invoice.po_number
            else f"Invoice {invoice.invoice_number} saved. It carries no purchase "
            "order number, so it is waiting for a person."
        ),
        warnings=result.warnings,
        invoice_number=invoice.invoice_number,
        po_numbers=[invoice.po_number] if invoice.po_number else [],
    )


# ---------- matching ----------

def recompute_match(session: Session, record: InvoiceRecord) -> None:
    """Run the matching rules for one saved invoice and store the verdict.

    A resolved invoice is never touched: its decision is final.
    """
    if record.status == InvoiceStatus.RESOLVED.value:
        return

    # An invoice with no purchase order number has nothing to be matched
    # against. Looking it up anyway would compile to `po_number IS NULL` and
    # could pair the invoice with an unrelated row.
    po_record = None
    deal_records: list[DealRecord] = []
    if record.po_number:
        po_record = session.scalar(
            select(PurchaseOrderRecord).where(
                PurchaseOrderRecord.org_id == record.org_id,
                PurchaseOrderRecord.po_number == record.po_number,
            )
        )
        deal_records = list(
            session.scalars(
                select(DealRecord).where(
                    DealRecord.org_id == record.org_id,
                    DealRecord.po_number == record.po_number,
                )
            )
        )

    was = record.status
    result = matching.match_invoice(
        invoice_to_domain(record),
        po_to_domain(po_record) if po_record is not None else None,
        [deal_to_domain(d) for d in deal_records],
    )

    record.status = result.status.value
    record.reason_code = result.reason_code.value if result.reason_code else None
    record.expected_amount = result.expected_amount
    record.variance = result.variance

    reason = f" ({result.reason_code.value})" if result.reason_code else ""
    log_event(
        session,
        record.org_id,
        AuditEventType.MATCH_COMPUTED,
        f"{record.invoice_number} checked against {record.po_number}: "
        f"{result.status.value}{reason}.",
        invoice_number=record.invoice_number,
        po_number=record.po_number,
        details={
            "status": result.status.value,
            "reason_code": result.reason_code.value if result.reason_code else "",
            "expected_amount": str(result.expected_amount or ""),
            "variance": str(result.variance or ""),
            "deals_considered": str(len(deal_records)),
        },
    )

    if was and was != record.status:
        log_event(
            session,
            record.org_id,
            AuditEventType.STATUS_CHANGED,
            f"{record.invoice_number} moved from {was} to {record.status}.",
            invoice_number=record.invoice_number,
            po_number=record.po_number,
            details={"from": was, "to": record.status},
        )


def rematch_for_po_numbers(session: Session, org_id: int, po_numbers: set[str]) -> list[str]:
    """Re-run matching for every invoice of this organisation attached to these POs."""
    if not po_numbers:
        return []
    records = list(
        session.scalars(
            select(InvoiceRecord).where(
                InvoiceRecord.org_id == org_id,
                InvoiceRecord.po_number.in_(po_numbers),
            )
        )
    )
    for record in records:
        recompute_match(session, record)
    return [r.invoice_number for r in records]


def rematch_by_invoice_number(
    session: Session, org_id: int, invoice_numbers: list[str]
) -> list[str]:
    """Re-run matching for invoices named directly, PO or no PO."""
    if not invoice_numbers:
        return []
    records = list(
        session.scalars(
            select(InvoiceRecord).where(
                InvoiceRecord.org_id == org_id,
                InvoiceRecord.invoice_number.in_(invoice_numbers),
            )
        )
    )
    for record in records:
        recompute_match(session, record)
    return [r.invoice_number for r in records]


# ---------- the whole upload ----------

def ingest_files(
    session: Session,
    org_id: int,
    files: list[tuple[str, bytes]],
    user_id: int | None = None,
    org_domain: str = "",
) -> UploadResponse:
    """Save every uploaded file, then re-match every invoice it could affect.

    The file itself is kept too, so the evidence behind a decision can be
    produced months later.
    """
    ordered = sorted(files, key=lambda f: KIND_ORDER[kind_of(f[0])])

    reports: list[FileReport] = []
    touched_pos: set[str] = set()
    po_less: list[str] = []

    for filename, content in ordered:
        kind = kind_of(filename)
        if kind == "purchase_orders":
            report = save_purchase_orders(session, org_id, content, filename)
        elif kind == "transcript":
            report = save_deals(session, org_id, content, filename)
        elif kind == "email":
            report = save_email_deals(session, org_id, content, filename, org_domain)
        elif kind == "invoice":
            report = save_invoice(session, org_id, content, filename)
        else:
            report = FileReport(
                filename=filename,
                kind="unknown",
                ok=False,
                outcome="rejected",
                message="Only .csv (purchase orders), .pdf (invoices), .vtt "
                "(call transcripts) and .eml (emails) can be read.",
                errors=["Unsupported file type"],
            )
        reports.append(report)

        # Keep the file whatever the parser made of it: a rejected file is often
        # exactly the one someone needs to look at
        if kind != "unknown":
            documents.store(
                session,
                org_id,
                filename,
                kind,
                content,
                user_id=user_id,
                invoice_number=report.invoice_number,
                po_number=report.po_numbers[0] if report.po_numbers else None,
            )

        if report.ok:
            touched_pos.update(report.po_numbers)
            # An invoice naming no PO belongs to no PO, so re-matching by
            # purchase order would skip it and leave it with no verdict at
            # all. It still needs one: PO_NOT_FOUND is the verdict.
            if report.kind == "invoice" and not report.po_numbers:
                po_less.append(report.invoice_number)

    touched_invoices = rematch_for_po_numbers(session, org_id, touched_pos)
    touched_invoices += rematch_by_invoice_number(session, org_id, po_less)
    session.commit()

    # Report the status each invoice ended up with
    by_number = {
        r.invoice_number: r
        for r in session.scalars(
            select(InvoiceRecord).where(
                InvoiceRecord.org_id == org_id,
                InvoiceRecord.invoice_number.in_(touched_invoices),
            )
        )
    } if touched_invoices else {}

    for report in reports:
        if report.invoice_number and report.invoice_number in by_number:
            report.status = InvoiceStatus(by_number[report.invoice_number].status)

    return UploadResponse(reports=reports, invoices_touched=sorted(touched_invoices))
