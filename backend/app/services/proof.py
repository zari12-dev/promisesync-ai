"""The audit proof: everything behind one invoice, in a file you can keep.

`AUDIT_PROOF_GENERATED` has been in the audit event enum since the schemas were
written, with nothing producing one. This is that.

A proof is a single self-contained HTML file — no stylesheet, no image, no font
to fetch — so it still renders years later on a machine that has never heard of
this app, and it prints to PDF from any browser. The same content is available
as JSON for anything that wants to read it rather than look at it.
"""

from datetime import datetime, timezone
from html import escape

from sqlalchemy.orm import Session

from app.models.invoice import InvoiceRecord
from app.rules import matching
from app.schemas.api import InvoiceDetail
from app.services import documents


def build(
    session: Session,
    record: InvoiceRecord,
    detail: InvoiceDetail,
    generated_by: str,
) -> dict:
    """Everything that explains this invoice's status, as plain data."""
    files = documents.for_invoice(session, record.org_id, record.invoice_number)

    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "generated_by": generated_by,
        "invoice": detail.model_dump(mode="json"),
        "documents": [
            {
                "id": f.id,
                "filename": f.filename,
                "kind": f.kind,
                "size_bytes": f.size_bytes,
                "sha256": f.file_hash,
                "uploaded_at": f.uploaded_at.isoformat() if f.uploaded_at else None,
            }
            for f in files
        ],
        "rules": {
            "tolerance": str(matching.TOLERANCE),
            "minimum_confidence": matching.MIN_CONFIDENCE,
            "signoff_above": str(matching.SIGNOFF_AMOUNT),
            "minimum_call_note_characters": matching.MIN_CALL_NOTE,
        },
    }


def _row(label: str, value: str) -> str:
    return f"<tr><th>{escape(label)}</th><td>{escape(value)}</td></tr>"


def to_html(proof: dict, audit: list[dict]) -> str:
    """The proof as one self-contained page.

    Deliberately plain: no external anything, so it survives being emailed,
    archived, or opened on a machine with no network.
    """
    invoice = proof["invoice"]
    po = invoice.get("purchase_order") or {}
    decision = invoice.get("decision")

    def money(value) -> str:
        return "—" if value in (None, "") else str(value)

    breakdown = "".join(
        f"<tr><td>{escape(step['label'])}</td>"
        f"<td class='n'>{escape(money(step.get('amount')))}</td></tr>"
        + (
            f"<tr><td colspan='2' class='q'>“{escape(step['note'])}”</td></tr>"
            if step.get("note") and step.get("kind") == "deduction"
            else ""
        )
        for step in invoice.get("breakdown", [])
    )

    deals = "".join(
        f"<div class='deal'><p><b>{escape(d['deal_type'].replace('_', ' ').title())}</b>"
        f" — {'counted' if d['applicable'] else 'not counted'}, "
        f"confidence {round(d['confidence'] * 100)}%</p>"
        f"<p class='q'>“{escape(d['quote'])}”</p>"
        f"<p class='m'>{escape(d['supplier_speaker'])}, {escape(str(d['meeting_at']))}"
        f" · {escape(d['source'])} · from {escape(d['source_file'])}</p>"
        + (
            f"<p class='m'>Buyer answered: “{escape(d['buyer_quote'])}”</p>"
            if d.get("buyer_quote")
            else ""
        )
        + f"<p class='m'>{escape(d['reason'])}</p></div>"
        for d in invoice.get("deals", [])
    )

    files = "".join(
        f"<tr><td>{escape(f['filename'])}</td><td>{escape(f['kind'])}</td>"
        f"<td class='n'>{f['size_bytes']}</td><td class='h'>{escape(f['sha256'])}</td></tr>"
        for f in proof["documents"]
    )

    trail = "".join(
        f"<tr><td>{escape(str(e['created_at']))}</td><td>{escape(e['event_type'])}</td>"
        f"<td>{escape(e['message'])}</td><td>{escape(e['actor'])}</td></tr>"
        for e in audit
    )

    decision_block = (
        "<h2>Decision</h2><table>"
        + _row("Action", decision["action"].replace("_", " "))
        + _row("Decided by", decision["decided_by"])
        + _row("When", str(decision["decided_at"]))
        + _row("Status before", decision["from_status"])
        + _row("Signed off", "yes" if decision["signed_off"] else "not required")
        + "</table>"
        + f"<p class='q'>{escape(decision['call_note'])}</p>"
        if decision
        else "<h2>Decision</h2><p>No decision was required for this invoice.</p>"
    )

    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<title>Audit proof — {escape(invoice['invoice_number'])}</title>
<style>
 body{{font:14px/1.5 Georgia,serif;color:#14161a;max-width:46em;margin:2em auto;padding:0 1em}}
 h1{{font-size:1.6em;margin:0}} h2{{font-size:1.1em;margin:1.8em 0 .5em;
   border-bottom:2px solid #14161a;padding-bottom:.2em}}
 table{{width:100%;border-collapse:collapse;margin:.5em 0}}
 th,td{{text-align:left;padding:.35em .5em .35em 0;border-bottom:1px solid #dcdfe2;
   vertical-align:top}}
 th{{width:14em;font-weight:normal;color:#5b6168}}
 .n{{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}}
 .q{{font-style:italic;color:#5b6168;border-left:2px solid #dcdfe2;padding-left:.7em;margin:.4em 0}}
 .m{{color:#5b6168;font-size:.9em;margin:.2em 0}}
 .h{{font-family:monospace;font-size:.75em;word-break:break-all}}
 .deal{{border:1px solid #dcdfe2;padding:.7em;margin:.6em 0}}
 .meta{{color:#5b6168;font-size:.9em}}
 @media print{{body{{margin:0}}}}
</style></head><body>
<h1>Audit proof</h1>
<p class="meta">Invoice {escape(invoice['invoice_number'])} ·
 generated {escape(proof['generated_at'])} by {escape(proof['generated_by'])}</p>

<h2>Invoice</h2>
<table>
{_row("Invoice number", invoice['invoice_number'])}
{_row("Vendor", invoice['vendor'])}
{_row("Purchase order", invoice['po_number'])}
{_row("Invoice date", str(invoice['invoice_date']))}
{_row("Due date", str(invoice['due_date']))}
{_row("Total billed", money(invoice['total_due']))}
{_row("Status", invoice['status'])}
{_row("Reason", invoice.get('reason_code') or "—")}
{_row("Read confidence", f"{round(invoice['extraction_confidence'] * 100)}%")}
</table>

<h2>Purchase order</h2>
{"<table>" + _row("Number", po.get("po_number", "")) + _row("Vendor", po.get("vendor", ""))
  + _row("Item", po.get("item", "")) + _row("Quantity", str(po.get("quantity", "")))
  + _row("Unit price", money(po.get("unit_price"))) + _row("Order total", money(po.get("total_amount")))
  + "</table>" if po else "<p>No purchase order was matched to this invoice.</p>"}

<h2>How the figures were reached</h2>
<table>{breakdown}</table>

<h2>Deals found on calls</h2>
{deals or "<p>No deals were found for this purchase order.</p>"}

{decision_block}

<h2>Source documents</h2>
{"<table><tr><th>File</th><th>Kind</th><th class='n'>Bytes</th><th>SHA-256</th></tr>"
  + files + "</table>" if files else "<p>No source files are held for this invoice.</p>"}

<h2>Audit trail</h2>
<table><tr><th>When</th><th>Event</th><th>What happened</th><th>Actor</th></tr>{trail}</table>

<h2>Rules applied</h2>
<table>
{_row("Difference treated as zero", "up to " + proof['rules']['tolerance'])}
{_row("Minimum read confidence", f"{round(proof['rules']['minimum_confidence'] * 100)}%")}
{_row("Sign-off required above", proof['rules']['signoff_above'])}
{_row("Minimum call note", f"{proof['rules']['minimum_call_note_characters']} characters")}
</table>
</body></html>
"""
