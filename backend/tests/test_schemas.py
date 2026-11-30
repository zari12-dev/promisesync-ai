import csv
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.schemas.purchase_order import PurchaseOrder

PO_CSV = Path(__file__).parent / "fixtures" / "po_export_ERP.csv"


def load_po_rows():
    with PO_CSV.open(newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def test_every_po_row_in_the_real_export_is_valid():
    rows = load_po_rows()

    pos = [PurchaseOrder(**row) for row in rows]

    assert len(pos) == 3
    assert [po.po_number for po in pos] == ["PO-104", "PO-111", "PO-120"]


def test_po_104_values_are_read_exactly():
    row = next(r for r in load_po_rows() if r["po_number"] == "PO-104")

    po = PurchaseOrder(**row)

    assert po.vendor == "Acme Wholesale Supply"
    assert po.quantity == 100
    assert po.unit_price == Decimal("10.00")
    assert po.total_amount == Decimal("1000.00")
    assert po.created_date == date(2026, 10, 28)


def test_po_with_zero_quantity_is_rejected():
    row = load_po_rows()[0]
    row["quantity"] = "0"

    with pytest.raises(ValidationError):
        PurchaseOrder(**row)