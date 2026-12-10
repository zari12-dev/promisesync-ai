import io
import re
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from pypdf import PdfReader, PdfWriter

from app.core.config import settings
from app.parsers.invoice_pdf import parse_invoice_pdf, parse_invoice_text

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def month_first(monkeypatch):
    """A deployment whose suppliers print the month first, as QuickBooks does."""
    monkeypatch.setattr(settings, "invoice_date_order", "month_first")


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


def test_an_invoice_with_no_po_number_is_kept_and_said_so():
    """Deliberate change of contract.

    This used to be an error, which threw the invoice away. Most real
    invoices carry no purchase order number at all, and one that cannot be
    matched is still one somebody has to pay — so it is read, kept, and the
    missing number is reported for a reviewer to act on.
    """
    text = real_text("invoice_INV-2281_PO-104.pdf").replace("PO Number: PO-104", "")
    result = parse_invoice_text(text, "edited.pdf")

    assert result.ok, "the invoice must survive"
    assert result.invoice.po_number is None
    assert result.invoice.total_due == Decimal("1000.00"), "the figures still read"
    assert "No purchase order number on this invoice" in result.warnings


def test_a_scanned_pdf_is_kept_with_every_field_named_as_a_gap():
    """This asserted the opposite until the contract was changed on
    purpose: a scan used to be flagged and then thrown away, so a real
    supplier document reached no reviewer at all. It is now kept, named
    after its own fingerprint, with nothing invented to fill the blanks."""
    writer = PdfWriter()
    writer.add_blank_page(width=612, height=792)
    buffer = io.BytesIO()
    writer.write(buffer)

    result = parse_invoice_pdf(buffer.getvalue(), "scan_0042.pdf")

    assert result.ok
    assert result.errors == []
    invoice = result.invoice
    assert invoice.invoice_number.startswith("UNREAD-")
    assert invoice.total_due is None
    assert invoice.invoice_date is None
    assert invoice.lines == []
    assert "total due" in invoice.missing
    assert invoice.extraction_confidence == 0.0


def test_file_that_is_not_a_pdf_is_an_error():
    result = parse_invoice_pdf(b"this is not a pdf", "notes.pdf")

    assert not result.ok
    assert result.errors == ["This file is not a readable PDF"]

# ---------- layouts other accounting packages print ----------

ZOHO = """ POWERED BY
1
Sub Total 5,600.00
Total $5,600.00
Balance Due $5,600.00
Invoice Date : 09 Dec 2026
Terms : Due on Receipt
Due Date : 09 Dec 2026
Abeer Ahmad
Punjab
Pakistan
abeerahmad204@gmail.com
INVOICE
# INV-000013
Bill To
Dastaq
# Item & Description Qty Rate Amount
1 software development services 160.00 35.00 5,600.00
Notes
Thanks for your business.
"""


def test_a_zoho_invoice_is_read():
    """Not one label matches the ACME template this parser was born on."""
    result = parse_invoice_text(ZOHO, "INV-000013.pdf")

    assert result.ok, result.errors
    invoice = result.invoice
    assert invoice.invoice_number == "INV-000013"
    assert invoice.total_due == Decimal("5600.00")
    assert invoice.subtotal == Decimal("5600.00")
    assert invoice.tax == Decimal("0.00"), "no tax line means zero, not a failure"
    assert invoice.invoice_date == date(2026, 12, 9)
    assert invoice.po_number is None
    assert len(invoice.lines) == 1
    assert invoice.lines[0].quantity == 160
    assert invoice.lines[0].unit_price == Decimal("35.00")


def test_the_supplier_is_not_a_figure_from_the_totals_box():
    """A PDF's text arrives in storage order, not reading order."""
    assert parse_invoice_text(ZOHO, "x.pdf").invoice.vendor == "Abeer Ahmad"


@pytest.mark.parametrize(
    "label",
    ["Total Due:", "Balance Due", "Amount Due :", "Grand Total", "Total"],
)
def test_the_total_is_found_whatever_it_is_called(label):
    text = f"ACME LTD\nInvoice No: INV-1\nInvoice Date: 01 Jan 2026\nDescription Qty Unit Price Amount\nThing 2 $5.00 $10.00\n{label} $10.00\n"
    result = parse_invoice_text(text, "x.pdf")

    assert result.ok, result.errors
    assert result.invoice.total_due == Decimal("10.00")


def test_sub_total_is_not_mistaken_for_the_total():
    """'Total' appears inside 'Sub Total'. Order of labels is load-bearing."""
    text = "ACME LTD\nInvoice No: INV-1\nInvoice Date: 01 Jan 2026\nDescription Qty Unit Price Amount\nThing 2 $5.00 $10.00\nSub Total 10.00\nTax 2.00\nBalance Due 12.00\n"
    result = parse_invoice_text(text, "x.pdf")

    assert result.invoice.subtotal == Decimal("10.00")
    assert result.invoice.total_due == Decimal("12.00")


@pytest.mark.parametrize(
    "written,expected",
    [
        ("2026-12-09", date(2026, 12, 9)),
        ("09 Dec 2026", date(2026, 12, 9)),
        ("9 December 2026", date(2026, 12, 9)),
        ("Dec 09, 2026", date(2026, 12, 9)),
        ("25/12/2026", date(2026, 12, 25)),
    ],
)
def test_dates_are_read_however_they_are_written(written, expected):
    text = f"ACME LTD\nInvoice No: INV-1\nInvoice Date: {written}\nDescription Qty Unit Price Amount\nThing 1 $1.00 $1.00\nTotal Due: $1.00\n"
    assert parse_invoice_text(text, "x.pdf").invoice.invoice_date == expected


def test_an_ambiguous_slash_date_is_refused_rather_than_guessed():
    """09/12/2026 is December in Karachi and September in Chicago.

    Being three months wrong about a due date is worse than saying so, so
    no date is stored. The rest of the invoice is read and kept: the gap is
    the date, not the document.
    """
    text = "ACME LTD\nInvoice No: INV-1\nInvoice Date: 09/12/2026\nDescription Qty Unit Price Amount\nThing 1 $1.00 $1.00\nTotal Due: $1.00\n"
    result = parse_invoice_text(text, "x.pdf")

    assert result.ok
    assert result.invoice.invoice_date is None
    assert "invoice date" in result.invoice.missing
    assert result.invoice.total_due == Decimal("1.00")


def test_a_missing_due_date_falls_back_and_admits_it():
    text = "ACME LTD\nInvoice No: INV-1\nInvoice Date: 01 Jan 2026\nDescription Qty Unit Price Amount\nThing 1 $1.00 $1.00\nTotal Due: $1.00\n"
    result = parse_invoice_text(text, "x.pdf")

    assert result.invoice.due_date == date(2026, 1, 1)
    assert "No due date found; the invoice date was used" in result.warnings


def test_a_fractional_quantity_is_reported_not_rounded():
    """7.5 hours cannot be stored as 7 without changing what was billed.

    The line is dropped rather than rounded, and the invoice is kept with
    "line items" named as a gap — the figures a person needs are on the
    PDF, which the review page links to.
    """
    text = "ACME LTD\nInvoice No: INV-1\nInvoice Date: 01 Jan 2026\nDescription Qty Unit Price Amount\nConsulting 7.5 $100.00 $750.00\nTotal Due: $750.00\n"
    result = parse_invoice_text(text, "x.pdf")

    assert any("fractional quantity" in w for w in result.warnings)
    assert result.invoice.lines == []
    assert "line items" in result.invoice.missing
    assert result.invoice.total_due == Decimal("750.00")


def test_a_currency_symbol_does_not_swallow_the_line():
    """to_money used to choke on '$', and the row vanished without a word."""
    text = "ACME LTD\nInvoice No: INV-1\nInvoice Date: 01 Jan 2026\nDescription Qty Unit Price Amount\nThing 3 $4.00 $12.00\nTotal Due: $12.00\n"
    result = parse_invoice_text(text, "x.pdf")

    assert len(result.invoice.lines) == 1
    assert result.invoice.lines[0].amount == Decimal("12.00")


# ---------- what QuickBooks actually prints ----------
#
# Taken from a real QuickBooks PDF, character for character: an abbreviating
# full stop AND a colon after the label, a U+2212 minus rather than a hyphen,
# and one table row that the PDF broke across three lines with the product
# name stored outside the table altogether.

QUICKBOOKS = """INVOICE
Invoice details
Invoice no.: 1001
Invoice date: 12/09/2026
Due date: 01/08/2027
# Product or service Description Qty Rate Amount
1. 5500

$780.00 $4,290,000.00
Subtotal $4,290,000.00
Sales tax $45.00
Total $4,290,045.00
Chair"""


def test_a_label_may_end_in_a_full_stop_and_a_colon(month_first):
    """"Invoice no.: 1001" — before, the value read back was ".:" itself."""
    result = parse_invoice_text(QUICKBOOKS, "quickbooks-invoice.pdf")

    assert result.ok, result.errors
    assert result.invoice.invoice_number == "1001"


def test_a_row_split_across_the_pdf_is_rejoined(month_first):
    result = parse_invoice_text(QUICKBOOKS, "quickbooks-invoice.pdf")

    assert result.ok, result.errors
    assert len(result.invoice.lines) == 1
    line = result.invoice.lines[0]
    assert line.quantity == 5500
    assert line.unit_price == Decimal("780.00")
    assert line.amount == Decimal("4290000.00")


def test_a_description_stored_outside_the_table_is_not_guessed(month_first):
    """The name sits after the totals in the PDF's own order, where nothing
    tells it from a footer. Naming the wrong product on a bill somebody is
    about to pay is worse than admitting it was not readable."""
    result = parse_invoice_text(QUICKBOOKS, "quickbooks-invoice.pdf")

    assert result.invoice.lines[0].description == "Item (description not readable)"
    assert any("description was not" in w for w in result.warnings)


def test_a_minus_sign_is_never_swallowed_by_the_label_separator(month_first):
    """QuickBooks writes a credit with U+2212, and a separator dash is the
    same character. Reading -2,144,550 as +2,144,550 would turn a credit
    into a charge of two million — the exact error this tool exists to catch.
    A credit note is kept and put in front of a person, so what matters
    here is that its sign survives the read intact."""
    credit = QUICKBOOKS.replace("Total $4,290,045.00", "Total −$2,144,550.00")

    result = parse_invoice_text(credit, "credit.pdf")

    assert result.ok, result.errors
    assert result.invoice.total_due == Decimal("-2144550.00")


def test_a_dash_between_a_label_and_its_figure_is_still_a_separator(month_first):
    """Not every dash is a minus: "Total - $5,600.00" is a separator."""
    text = QUICKBOOKS.replace("Total $4,290,045.00", "Total - $4,290,045.00")

    result = parse_invoice_text(text, "dashed.pdf")

    assert result.ok, result.errors
    assert result.invoice.total_due == Decimal("4290045.00")


@pytest.mark.parametrize(
    "order,expected",
    [("month_first", date(2026, 12, 9)), ("day_first", date(2026, 9, 12))],
)
def test_the_date_order_is_declared_not_guessed(monkeypatch, order, expected):
    monkeypatch.setattr(settings, "invoice_date_order", order)

    result = parse_invoice_text(QUICKBOOKS, "quickbooks-invoice.pdf")

    assert result.ok, result.errors
    assert result.invoice.invoice_date == expected


def test_an_ambiguous_slash_date_is_refused_by_default(monkeypatch):
    """12/09/2026 is two different days three months apart. Guessing one
    moves a due date by a quarter, so the default refuses to. The invoice
    is still kept; only the date is left blank."""
    monkeypatch.setattr(settings, "invoice_date_order", "strict")

    result = parse_invoice_text(QUICKBOOKS, "quickbooks-invoice.pdf")

    assert result.ok
    assert result.invoice.invoice_date is None
    assert "invoice date" in result.invoice.missing


# ---------- no PDF is turned away ----------
#
# The contract these assert replaced one where four fields were required
# and anything short of them was refused. The invoices a parser understands
# least are the ones a person most needs to see, so nothing is refused now:
# what could not be read is named, and nothing is invented to fill it.

HEADER = "ACME LTD\nInvoice No: INV-1\nInvoice Date: 01 Jan 2026\n"
TABLE = "Description Qty Unit Price Amount\nThing 1 $1.00 $1.00\n"


@pytest.mark.parametrize(
    "text,gap",
    [
        (HEADER + TABLE, "total due"),                                  # no total
        ("ACME LTD\n" + TABLE + "Total Due: $1.00\n", "invoice number"),
        ("ACME LTD\nInvoice No: INV-1\n" + TABLE + "Total Due: $1.00\n", "invoice date"),
        (HEADER + "Total Due: $1.00\n", "line items"),                  # no table
    ],
)
def test_a_missing_field_is_named_and_the_invoice_is_kept(text, gap):
    result = parse_invoice_text(text, "x.pdf")

    assert result.ok, result.errors
    assert gap in result.invoice.missing
    assert any(gap in w for w in result.warnings)


def test_an_invoice_with_no_number_is_named_after_the_file_itself():
    """Something has to identify the row. The file's own fingerprint is
    stable, so re-uploading the same PDF lands on the same invoice rather
    than quietly creating a second one."""
    text = "ACME LTD\n" + TABLE + "Total Due: $1.00\n"

    first = parse_invoice_text(text, "x.pdf")
    again = parse_invoice_text(text, "x.pdf")

    assert first.invoice.invoice_number.startswith("UNREAD-")
    assert first.invoice.invoice_number == again.invoice.invoice_number


def test_every_gap_costs_confidence():
    """A half-read invoice must never look as trustworthy as a whole one."""
    whole = parse_invoice_text(HEADER + TABLE + "Total Due: $1.00\n", "x.pdf")
    partial = parse_invoice_text(HEADER + TABLE, "x.pdf")

    assert whole.invoice.missing == []
    assert partial.invoice.extraction_confidence < whole.invoice.extraction_confidence


def test_nothing_is_invented_to_fill_a_gap():
    """The subtotal is normally worked back from the total. With no total
    there is nothing to work back from, and adding up lines that may
    themselves be missing would put a figure on the page that no PDF says."""
    result = parse_invoice_text(HEADER + TABLE, "x.pdf")

    assert result.invoice.total_due is None
    assert result.invoice.subtotal is None
    assert "subtotal" in result.invoice.missing
