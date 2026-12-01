from decimal import Decimal
from pathlib import Path

from app.parsers.po_csv import parse_po_csv

REAL_CSV = (Path(__file__).parent / "fixtures" / "po_export_ERP.csv").read_bytes()


def edited(old: str, new: str) -> bytes:
    """A copy of the real CSV with one change."""
    return REAL_CSV.replace(old.encode(), new.encode())


def test_real_erp_export_is_read_without_errors():
    result = parse_po_csv(REAL_CSV)

    assert result.ok
    assert [po.po_number for po in result.purchase_orders] == ["PO-104", "PO-111", "PO-120"]
    assert result.purchase_orders[2].total_amount == Decimal("1250.00")


def test_excel_bom_is_ignored():
    result = parse_po_csv(b"\xef\xbb\xbf" + REAL_CSV)

    assert result.ok
    assert len(result.purchase_orders) == 3


def test_missing_column_is_reported():
    result = parse_po_csv(edited("unit_price,", ""))

    assert not result.ok
    assert result.errors == ["Missing columns: unit_price"]


def test_bad_quantity_reports_the_row_number():
    result = parse_po_csv(edited("PO-111,Brightline Packaging,Corrugated Box Large,420",
                                 "PO-111,Brightline Packaging,Corrugated Box Large,abc"))

    assert not result.ok
    assert result.errors[0].startswith("Row 3: quantity")


def test_duplicate_po_number_is_reported():
    result = parse_po_csv(edited("PO-111", "PO-104"))

    assert any("duplicate po_number PO-104" in e for e in result.errors)


def test_total_that_does_not_add_up_is_reported():
    result = parse_po_csv(edited("4200.00", "4300.00"))

    assert any("Row 3: total_amount 4300.00" in e for e in result.errors)


def test_non_utf8_file_is_reported():
    result = parse_po_csv("po_number\nPO-1 café".encode("utf-16"))

    assert not result.ok
    assert "UTF-8" in result.errors[0]