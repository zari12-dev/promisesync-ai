"""Reads a supplier invoice PDF into an Invoice record."""

import io
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal

from pydantic import ValidationError
from pypdf import PdfReader
from pypdf.errors import PdfReadError

from app.schemas.invoice import Invoice, InvoiceLine

MONEY = r"\$?([\d,]+\.\d{2})"

FIELDS = {
    "invoice_number": r"Invoice No:\s*(\S+)",
    "invoice_date": r"Invoice Date:\s*(\d{1,2} \w{3} \d{4})",
    "due_date": r"Due Date:\s*(\d{1,2} \w{3} \d{4})",
    "po_number": r"PO Number:\s*(\S+)",
    "subtotal": r"Subtotal:\s*" + MONEY,
    "tax": r"Tax[^:]*:\s*" + MONEY,
    "total_due": r"Total Due:\s*" + MONEY,
}
PAYMENT_TERMS = r"Payment terms:\s*(.+)"
LINE = re.compile(
    r"^(?P<description>.+?)\s+(?P<quantity>\d+)\s+" + MONEY + r"\s+" + MONEY + r"\s*$"
)


@dataclass
class InvoiceParseResult:
    """What came out of one PDF. flagged = kept but not matched."""

    invoice: Invoice | None = None
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    flagged: bool = False

    @property
    def ok(self) -> bool:
        return self.invoice is not None and not self.errors


def to_money(text: str) -> Decimal:
    return Decimal(text.replace(",", ""))


def to_date(text: str) -> date:
    return datetime.strptime(text, "%d %b %Y").date()


def read_lines(text: str) -> list[InvoiceLine]:
    """Rows between the 'Description' header and 'Subtotal:'."""
    lines, inside = [], False
    for row in text.splitlines():
        if row.strip().startswith("Description"):
            inside = True
            continue
        if row.strip().startswith("Subtotal"):
            break
        match = LINE.match(row.strip()) if inside else None
        if match:
            desc, qty, price, amount = match.groups()
            lines.append(
                InvoiceLine(
                    description=desc.strip(),
                    quantity=int(qty),
                    unit_price=to_money(price),
                    amount=to_money(amount),
                )
            )
    return lines


def check_arithmetic(
    lines: list[InvoiceLine], subtotal: Decimal, tax: Decimal, total: Decimal
) -> list[str]:
    """Every sum on the invoice must add up. Each failure lowers confidence."""
    problems = []
    for line in lines:
        if line.quantity * line.unit_price != line.amount:
            problems.append(f"Line '{line.description}': quantity x unit price is not the amount")
    if sum((l.amount for l in lines), Decimal("0")) != subtotal:
        problems.append("Line amounts do not add up to the subtotal")
    if subtotal + tax != total:
        problems.append("Subtotal plus tax is not the total due")
    return problems


def parse_invoice_text(text: str, source_file: str) -> InvoiceParseResult:
    result = InvoiceParseResult()

    found = {}
    for name, pattern in FIELDS.items():
        match = re.search(pattern, text)
        if match:
            found[name] = match.group(1).strip()
    missing = [name for name in FIELDS if name not in found]
    if missing:
        result.errors.append(f"Could not find on the invoice: {', '.join(missing)}")
        return result

    lines = read_lines(text)
    if not lines:
        result.errors.append("Could not find any invoice lines")
        return result

    vendor = next((row.strip() for row in text.splitlines() if row.strip()), "")
    terms = re.search(PAYMENT_TERMS, text)

    try:
        subtotal, tax, total = (to_money(found[k]) for k in ("subtotal", "tax", "total_due"))
        problems = check_arithmetic(lines, subtotal, tax, total)
        result.warnings.extend(problems)
        confidence = max(1.0 - 0.15 * len(problems), 0.0)

        result.invoice = Invoice(
            invoice_number=found["invoice_number"],
            vendor=vendor,
            po_number=found["po_number"],
            invoice_date=to_date(found["invoice_date"]),
            due_date=to_date(found["due_date"]),
            lines=lines,
            subtotal=subtotal,
            tax=tax,
            total_due=total,
            payment_terms=terms.group(1).strip() if terms else None,
            source_file=source_file,
            extraction_confidence=confidence,
        )
    except (ValueError, ValidationError) as e:
        result.errors.append(f"Invoice values are not valid: {e}")
    return result


def parse_invoice_pdf(content: bytes, source_file: str) -> InvoiceParseResult:
    try:
        reader = PdfReader(io.BytesIO(content))
        text = "\n".join(page.extract_text() or "" for page in reader.pages)
    except (PdfReadError, ValueError):
        return InvoiceParseResult(errors=["This file is not a readable PDF"])

    if not text.strip():
        return InvoiceParseResult(
            flagged=True,
            warnings=["No text layer found (scanned PDF). Kept, not matched."],
        )
    return parse_invoice_text(text, source_file)