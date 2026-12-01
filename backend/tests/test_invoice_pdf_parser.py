import io
import re
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from pypdf import PdfReader, PdfWriter

from app.parsers.invoice_pdf import parse_invoice_pdf, parse_invoice_text

FIXTURES = Path(__file__).parent / "fixtures"


def read(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()


@pytest.mark.parametrize(
    "file, number, po, vendor, total",
    [
        ("invoice_INV-2281_PO-104.pdf", "INV-2281", "PO-104", "ACME WHOLESALE SUPPLY", "1000.00"),
        ("invoice_INV-2285_PO-111.pdf", "INV-2285", "PO-111", "BRIGHTLINE PACKAGING", "4200.00"),
        ("invoice_INV-2294_PO-120.pdf", "INV-2294", "PO-120", "DELTA FREIGHT CO", "1250.00"),
    ],
)
def test_real_invoices_are_read(file, number, po, vendor, total):
    result = parse_invoice_pdf(read(file), file)

    assert result.ok
    assert result.invoice.invoice_number == number
    assert result.invoice.po_number == po
    assert result.invoice.vendor == vendor
    assert result.invoice.total_due == Decimal(total)
    assert result.invoice.extraction_confidence == 1.0
    assert result.warnings == []


def test_acme_invoice_details_match_the_pdf():
    inv = parse_invoice_pdf(read("invoice_INV-2281_PO-104.pdf"), "invoice_INV-2281_PO-104.pdf").invoice

    assert inv.invoice_date == date(2026, 11, 10)
    assert inv.due_date == date(2026, 12, 10)
    assert inv.payment_terms == "Net 30"
    assert len(inv.lines) == 1
    assert inv.lines[0].description == "Widget A (Standard)"
    assert inv.lines[0].quantity == 100
    assert inv.lines[0].unit_price == Decimal("10.00")


def test_description_with_numbers_is_kept_whole():
    inv = parse_invoice_pdf(read("invoice_INV-2294_PO-120.pdf"), "x.pdf").invoice

    assert inv.lines[0].description == "Freight services Q4 (1 lot)"
    assert inv.lines[0].quantity == 1


def real_text(name: str) -> str:
    return PdfReader(io.BytesIO(read(name))).pages[0].extract_text()


def test_total_that_does_not_add_up_lowers_confidence():
    text = re.sub(
        r"Total Due:\s*\$4,200\.00",
        "Total Due: $4,250.00",
        real_text("invoice_INV-2285_PO-111.pdf"),
    )
    result = parse_invoice_text(text, "edited.pdf")

    assert result.ok
    assert result.invoice.extraction_confidence < 0.9
    assert "Subtotal plus tax is not the total due" in result.warnings


def test_missing_po_number_is_an_error():
    text = real_text("invoice_INV-2281_PO-104.pdf").replace("PO Number: PO-104", "")
    result = parse_invoice_text(text, "edited.pdf")

    assert not result.ok
    assert "po_number" in result.errors[0]


def test_scanned_pdf_is_flagged_not_failed():
    writer = PdfWriter()
    writer.add_blank_page(width=612, height=792)
    buffer = io.BytesIO()
    writer.write(buffer)

    result = parse_invoice_pdf(buffer.getvalue(), "scan_0042.pdf")

    assert result.flagged
    assert result.invoice is None
    assert result.errors == []


def test_file_that_is_not_a_pdf_is_an_error():
    result = parse_invoice_pdf(b"this is not a pdf", "notes.pdf")

    assert not result.ok
    assert result.errors == ["This file is not a readable PDF"]