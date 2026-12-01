"""Reads the ERP purchase order export (CSV) into PurchaseOrder records."""

import csv
import io
from dataclasses import dataclass, field

from pydantic import ValidationError

from app.schemas.purchase_order import PurchaseOrder

REQUIRED_COLUMNS = [
    "po_number",
    "vendor",
    "item",
    "quantity",
    "unit_price",
    "total_amount",
    "status",
    "created_date",
]


@dataclass
class POParseResult:
    """What came out of one CSV file. If errors is not empty, save nothing."""

    purchase_orders: list[PurchaseOrder] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors


def parse_po_csv(content: bytes) -> POParseResult:
    result = POParseResult()

    # utf-8-sig also removes the hidden BOM that Excel adds
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        result.errors.append("File is not UTF-8 text. Export the CSV as UTF-8.")
        return result

    reader = csv.DictReader(io.StringIO(text))
    columns = [c.strip() for c in (reader.fieldnames or [])]
    missing = [c for c in REQUIRED_COLUMNS if c not in columns]
    if missing:
        result.errors.append(f"Missing columns: {', '.join(missing)}")
        return result

    seen: set[str] = set()
    # Row 1 is the header, so data starts at row 2
    for row_number, raw in enumerate(reader, start=2):
        row = {k.strip(): (v or "").strip() for k, v in raw.items() if k}
        if not any(row.values()):
            continue  # skip empty lines

        try:
            po = PurchaseOrder(**row)
        except ValidationError as e:
            first = e.errors()[0]
            result.errors.append(f"Row {row_number}: {first['loc'][0]} - {first['msg']}")
            continue

        if po.po_number in seen:
            result.errors.append(f"Row {row_number}: duplicate po_number {po.po_number}")
            continue
        if po.quantity * po.unit_price != po.total_amount:
            result.errors.append(
                f"Row {row_number}: total_amount {po.total_amount} is not "
                f"quantity x unit_price ({po.quantity * po.unit_price})"
            )
            continue

        seen.add(po.po_number)
        result.purchase_orders.append(po)

    if not result.purchase_orders and not result.errors:
        result.errors.append("The file has no purchase order rows.")
    return result