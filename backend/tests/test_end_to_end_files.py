"""All real files, read by the parsers, through the rules. No values typed by hand."""

from decimal import Decimal
from pathlib import Path

import pytest

from app.extraction.deals import extract_deals
from app.parsers.invoice_pdf import parse_invoice_pdf
from app.parsers.po_csv import parse_po_csv
from app.parsers.transcript import parse_transcript
from app.rules.matching import match_invoice
from app.schemas.common import InvoiceStatus, ReasonCode

FIXTURES = Path(__file__).parent / "fixtures"


def all_deals():
    deals = []
    for path in sorted(FIXTURES.glob("*.vtt")):
        raw = path.read_bytes()
        deals += extract_deals(parse_transcript(raw, path.name), raw.decode("utf-8-sig"))
    return deals


POS = {po.po_number: po for po in parse_po_csv((FIXTURES / "po_export_ERP.csv").read_bytes()).purchase_orders}
DEALS = all_deals()


@pytest.mark.parametrize(
    "pdf, status, reason, expected, variance",
    [
        ("invoice_INV-2281_PO-104.pdf", InvoiceStatus.OVERBILLED, ReasonCode.OVERBILLED, "850.00", "150.00"),
        ("invoice_INV-2285_PO-111.pdf", InvoiceStatus.VERIFIED, None, "4200.00", "0.00"),
        ("invoice_INV-2294_PO-120.pdf", InvoiceStatus.PENDING_REVIEW, ReasonCode.UNCONFIRMED_DEAL, "1250.00", "0.00"),
    ],
)
def test_real_files_end_to_end(pdf, status, reason, expected, variance):
    invoice = parse_invoice_pdf((FIXTURES / pdf).read_bytes(), pdf).invoice
    deals = [d for d in DEALS if d.po_number == invoice.po_number]

    result = match_invoice(invoice, POS.get(invoice.po_number), deals)

    assert result.status == status
    assert result.reason_code == reason
    assert result.expected_amount == Decimal(expected)
    assert result.variance == Decimal(variance)