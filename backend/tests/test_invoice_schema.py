from datetime import date
from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.schemas.invoice import Invoice


def inv_2281():
    """Values copied from invoice_INV-2281_PO-104.pdf."""
    return {
        "invoice_number": "INV-2281",
        "vendor": "Acme Wholesale Supply",
        "po_number": "PO-104",
        "invoice_date": "2026-11-10",
        "due_date": "2026-12-10",
        "lines": [
            {
                "description": "Widget A (Standard)",
                "quantity": "100",
                "unit_price": "10.00",
                "amount": "1000.00",
            }
        ],
        "subtotal": "1000.00",
        "tax": "0.00",
        "total_due": "1000.00",
        "payment_terms": "Net 30",
        "source_file": "invoice_INV-2281_PO-104.pdf",
        "extraction_confidence": 0.97,
    }


def test_invoice_2281_is_valid():
    inv = Invoice(**inv_2281())

    assert inv.total_due == Decimal("1000.00")
    assert inv.due_date == date(2026, 12, 10)
    assert inv.lines[0].quantity == 100


def test_an_invoice_whose_lines_could_not_be_read_is_still_an_invoice():
    """This required at least one line until the contract was changed on
    purpose. Demanding a readable table threw away the invoices laid out
    in ways the parser does not know — the ones a person most needs to
    see. The gap is named instead, and the matching rules refuse to judge
    an invoice that has one."""
    data = inv_2281()
    data["lines"] = []
    data["missing"] = ["line items"]

    invoice = Invoice(**data)

    assert invoice.lines == []
    assert invoice.missing == ["line items"]


def test_confidence_above_100_percent_is_rejected():
    data = inv_2281()
    data["extraction_confidence"] = 1.5

    with pytest.raises(ValidationError):
        Invoice(**data)