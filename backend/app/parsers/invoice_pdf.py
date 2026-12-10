"""Reads a supplier invoice PDF into an Invoice record.

Every accounting package prints the same invoice differently. Zoho writes
"Sub Total 5,600.00" and "# INV-000013"; the ACME template writes
"Subtotal: $1,000.00" and "Invoice No: INV-2281"; Xero, QuickBooks and Sage
each pick their own words again. A parser tied to one layout reads one
supplier's invoices and silently fails on everybody else's.

So nothing here looks for an exact string. Each field has a list of labels it
answers to, anchored to the start of a line, longest and most specific first —
"balance due" is tried before "total", or "Sub Total 5,600.00" would be read
as the total.

What is genuinely required is small: an invoice number, a date, at least one
line, and a total. A missing PO number is not an error — it is a fact about
the invoice, and the matching rules already know what to do with it. An
invoice nobody can match is still an invoice somebody has to pay.
"""

import hashlib
import io
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from pydantic import ValidationError
from pypdf import PdfReader
from pypdf.errors import PdfReadError

from app.core.config import settings
from app.schemas.invoice import Invoice, InvoiceLine

# A figure, with or without a currency mark, commas, or decimal places. The
# minus may sit on either side of the currency mark: QuickBooks prints a
# credit as "-$2,144,550.00", other packages as "$-2,144,550.00". The whole
# expression is captured and `to_money` strips what is not a number, so a
# sign that is missed here is a charge recorded where a credit belongs.
MONEY = r"(-?[^\S\n]*(?:[$£€][^\S\n]*)?-?[\d,]+(?:\.\d{1,2})?)"
NUMBER = r"([\d,]+(?:\.\d+)?)"

# Most specific first: "total" must be tried only once "sub total" and
# "balance due" have had their chance.
LABELS: dict[str, list[str]] = {
    "invoice_number": [
        "invoice no",
        "invoice number",
        "invoice num",
        "invoice id",
        "invoice #",
        "inv no",
        "bill no",
    ],
    "invoice_date": ["invoice date", "bill date", "issue date", "issued", "date of issue"],
    "due_date": ["due date", "payment due", "date due", "due on"],
    "po_number": [
        "purchase order no",
        "purchase order number",
        "purchase order",
        "po number",
        "po no",
        "p\\.o\\. number",
        "p\\.o\\. no",
        "po #",
        "customer po",
        "order number",
        "order no",
        "po",
    ],
    "subtotal": ["sub total", "sub-total", "subtotal", "net amount", "net total", "goods total"],
    "tax": ["sales tax", "tax", "vat", "gst", "hst"],
    "total_due": [
        "balance due",
        "amount due",
        "total due",
        "total payable",
        "grand total",
        "invoice total",
        "total amount",
        "total",
    ],
}

# Dates, in the order they are tried. ISO first because it cannot be misread.
DATE_FORMATS = ["%Y-%m-%d", "%d %b %Y", "%d %B %Y", "%b %d, %Y", "%B %d, %Y", "%d-%b-%Y"]
SLASH = re.compile(r"^(\d{1,2})/(\d{1,2})/(\d{2,4})$")

DATE_VALUE = r"([0-9]{1,2}[ \-/][A-Za-z0-9]{2,9}[ \-/][0-9]{2,4}|[0-9]{4}-[0-9]{2}-[0-9]{2}|[A-Za-z]{3,9} [0-9]{1,2}, [0-9]{4})"
TOKEN = r"([A-Za-z0-9][A-Za-z0-9\-_/]*)"

# "# INV-000013" on a line of its own, the way Zoho prints it. Case matters:
# it keeps the "# Item & Description Qty Rate Amount" header out.
BARE_NUMBER = re.compile(r"^#\s*([A-Z0-9][A-Z0-9\-_/]{2,})\s*$", re.MULTILINE)

PAYMENT_TERMS = re.compile(r"(?:payment )?terms\s*:?\s*(.+)", re.IGNORECASE)

# A table row: an optional row number, a description, then quantity, unit
# price and amount. Both the ACME and the Zoho tables fit this.
LINE = re.compile(
    r"^(?:\d{1,3}[.)]?\s+)?"
    r"(?P<description>.*?[A-Za-z].*?)\s+"
    r"(?P<quantity>" + NUMBER + r")\s+"
    r"(?P<unit_price>" + MONEY + r")\s+"
    r"(?P<amount>" + MONEY + r")\s*$"
)

# The same row with no description to be found. QuickBooks puts the product
# name outside the table in the PDF's own storage order, so the figures can
# be read when the name cannot. What it was for is then unknown, and saying
# so is the only honest option: guessing a nearby word could name the wrong
# product on an invoice somebody is about to pay.
FIGURES_ONLY = re.compile(
    r"^(?:\d{1,3}[.)]?\s+)?"
    r"(?P<quantity>" + NUMBER + r")\s+"
    r"(?P<unit_price>" + MONEY + r")\s+"
    r"(?P<amount>" + MONEY + r")\s*$"
)

UNKNOWN_ITEM = "Item (description not readable)"

# Where the table starts and stops.
TABLE_HEADER = re.compile(r"(description|item)", re.IGNORECASE)
TABLE_END = re.compile(
    r"^\s*(sub[\s-]*total|total|balance due|amount due|tax|vat|gst|notes|terms)\b",
    re.IGNORECASE,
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
    """A figure, however the template dressed it up.

    The currency mark is stripped here rather than in each caller: a named
    group wrapping MONEY captures the whole "$1,000.00", and a Decimal that
    chokes on the dollar sign used to make the line vanish without a word.
    """
    return Decimal(re.sub(r"[^\d.\-]", "", text))


def to_date(text: str) -> date | None:
    """Read a date written any of the usual ways. None when it cannot be read."""
    cleaned = text.strip().rstrip(".,")
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(cleaned, fmt).date()
        except ValueError:
            continue

    # 09/12/2026 is the ninth of December in most of the world and the
    # twelfth of September in the United States. Guessing wrong by three
    # months on a due date is worse than admitting the ambiguity, so by
    # default only an unambiguous slash date is accepted. A deployment that
    # knows what its suppliers print says so in INVOICE_DATE_ORDER, and
    # that is a declaration, not a guess.
    slash = SLASH.match(cleaned)
    if slash:
        a, b, year = (int(part) for part in slash.groups())
        year += 2000 if year < 100 else 0
        if a > 12 and b <= 12:
            return _safe_date(year, b, a)
        if b > 12 and a <= 12:
            return _safe_date(year, a, b)
        order = settings.invoice_date_order
        if order == "month_first":
            return _safe_date(year, a, b)
        if order == "day_first":
            return _safe_date(year, b, a)
    return None


def _safe_date(year: int, month: int, day: int) -> date | None:
    try:
        return date(year, month, day)
    except ValueError:
        return None


def find_field(text: str, name: str, value: str) -> str | None:
    """The value printed after any of the labels this field answers to."""
    for label in LABELS[name]:
        # Templates qualify a label in brackets — "Tax (0%):", "Total (USD):"
        # — and the figure belongs to the label regardless.
        # QuickBooks writes "Invoice no.: 1001" — an abbreviating full stop and
        # a colon, together. Allow a run of separator marks, not just one, or
        # the value read back is the punctuation itself.
        # A separator dash and a minus sign are the same character, and
        # getting it wrong turns a two-million-dollar credit into a charge.
        # Spacing tells them apart, and every template agrees on it: a sign
        # is printed against its figure, "Total -$2,144,550.00", while a
        # separator stands apart from it, "Total - $4,290,045.00". So a dash
        # followed by a space is punctuation; a dash against a number is not.
        pattern = (
            rf"^[^\S\n]*{label}\b[^\S\n]*(?:\([^)\n]*\))?[^\S\n]*"
            rf"(?:[.:#=]|-(?=[^\S\n])|-(?![^\S\n]*[$£€]?[^\S\n]*\d))*"
            rf"[^\S\n]*{value}"
        )
        match = re.search(pattern, text, re.IGNORECASE | re.MULTILINE)
        if match:
            return match.group(1).strip()
    return None


def read_lines(text: str) -> tuple[list[InvoiceLine], list[str]]:
    """The rows of the table, and anything about them worth saying out loud."""
    lines: list[InvoiceLine] = []
    warnings: list[str] = []
    inside = False
    region: list[str] = []

    for row in text.splitlines():
        stripped = row.strip()
        if not stripped:
            continue
        if not inside:
            # The header tells us the table has started; it is not itself a row.
            if TABLE_HEADER.search(stripped) and not LINE.match(stripped):
                inside = True
            continue
        if TABLE_END.match(stripped):
            break

        region.append(stripped)

        match = LINE.match(stripped)
        if not match:
            continue

        quantity = Decimal(match.group("quantity").replace(",", ""))
        if quantity != quantity.to_integral_value():
            # Hours and part-units are real, but the ledger stores whole
            # units. Rounding one silently would change what the supplier
            # billed, so the line is reported instead of quietly altered.
            warnings.append(
                f"Line '{match.group('description').strip()}' has a fractional "
                f"quantity ({quantity}), which cannot be stored yet"
            )
            continue
        if quantity <= 0:
            continue

        try:
            lines.append(
                InvoiceLine(
                    description=match.group("description").strip(),
                    quantity=int(quantity),
                    unit_price=to_money(match.group("unit_price")),
                    amount=to_money(match.group("amount")),
                )
            )
        except (InvalidOperation, ValidationError):
            continue

    if not lines and region:
        lines, warnings = read_split_row(region, warnings)

    return lines, warnings


def read_split_row(
    region: list[str], warnings: list[str]
) -> tuple[list[InvoiceLine], list[str]]:
    """One row that the PDF broke across several lines.

    A PDF stores text in its own order, not the order it is read in, so a
    single row can arrive as "1. 5500", a blank, then "$780.00 $4,290,000.00".
    Joined back together the figures are plain. The product name is a
    different matter: when it is stored outside the table there is nothing
    here to tell it from a footer, so the line says the description could not
    be read rather than naming the wrong thing.
    """
    joined = " ".join(region)

    match = LINE.match(joined)
    description = match.group("description").strip() if match else UNKNOWN_ITEM
    if match is None:
        match = FIGURES_ONLY.match(joined)
    if match is None:
        return [], warnings

    quantity = Decimal(match.group("quantity").replace(",", ""))
    if quantity != quantity.to_integral_value() or quantity <= 0:
        return [], warnings

    try:
        line = InvoiceLine(
            description=description,
            quantity=int(quantity),
            unit_price=to_money(match.group("unit_price")),
            amount=to_money(match.group("amount")),
        )
    except (InvalidOperation, ValidationError):
        return [], warnings

    if description == UNKNOWN_ITEM:
        warnings.append(
            "One line's figures were read but its description was not; "
            "check the invoice itself before approving."
        )
    else:
        warnings.append("One line was split across the PDF and rejoined.")
    return [line], warnings


def read_vendor(text: str) -> str:
    """Who sent it — the first line that reads like a name.

    A PDF's text comes out in the order the file stores it, not the order a
    person sees it, so "the first line" is often a figure from the totals
    box. Anything carrying money, a date, a known label or an address is
    skipped; what is left is usually the supplier.
    """
    noise = re.compile(
        r"^(powered by|invoice|tax invoice|bill to|bill|ship to|page \d|#|\d+$)",
        re.IGNORECASE,
    )
    has_money = re.compile(r"[$£€]|\d[\d,]*\.\d{2}")

    for row in text.splitlines():
        candidate = row.strip()
        if len(candidate) < 3 or noise.match(candidate):
            continue
        if has_money.search(candidate) or TABLE_END.match(candidate):
            continue
        if "@" in candidate or "://" in candidate:
            continue
        # "Due Date : 09 Dec 2026" is not a supplier, and it reaches here
        # because the line as a whole is not itself a date.
        if any(
            re.match(rf"^{label}\b", candidate, re.IGNORECASE)
            for labels in LABELS.values()
            for label in labels
        ):
            continue
        if to_date(candidate) is not None:
            continue
        if not re.search(r"[A-Za-z]{2}", candidate):
            continue
        return candidate[:200]
    return "Unknown supplier"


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


# What a PDF prints and what Python compares are not the same characters.
# QuickBooks writes its minus as U+2212 MINUS SIGN, not a hyphen; Word-made
# templates use en and em dashes; many PDFs separate figures with a non-
# breaking space. Each of these looks right to a person and matches nothing
# in a pattern, so they are folded to their plain equivalents before any
# field is read. The minus matters most: dropped, a credit becomes a charge.
PUNCTUATION = {
    "−": "-",   # minus sign
    "–": "-",   # en dash
    "—": "-",   # em dash
    "‒": "-",   # figure dash
    " ": " ",   # non-breaking space
    " ": " ",   # figure space
    " ": " ",   # narrow no-break space
    " ": " ",   # thin space
}


def normalise(text: str) -> str:
    """The same text written in the characters the patterns expect."""
    for odd, plain in PUNCTUATION.items():
        text = text.replace(odd, plain)
    return text


def parse_invoice_text(
    text: str, source_file: str, fingerprint: str | None = None
) -> InvoiceParseResult:
    """Read what the text will give up. Everything else becomes a gap.

    `fingerprint` identifies an invoice whose own number could not be read.
    It defaults to the hash of the text, so calling this directly still
    gives a stable name.
    """
    text = normalise(text)
    fingerprint = fingerprint or hashlib.sha256(text.encode("utf-8")).hexdigest()
    result = InvoiceParseResult()

    number = find_field(text, "invoice_number", TOKEN)
    if not number:
        bare = BARE_NUMBER.search(text)
        number = bare.group(1) if bare else None

    total_text = find_field(text, "total_due", MONEY)

    # Nothing below is required. A field that cannot be read is recorded as
    # a gap and the invoice goes to a person; it is never dropped, and no
    # blank is filled with a guess.
    missing: list[str] = []

    if not number:
        # Something has to identify the row. The file's own fingerprint is
        # the one thing every PDF has, and it is stable: the same file
        # re-uploaded lands on the same invoice instead of a second copy.
        number = f"UNREAD-{fingerprint[:10].upper()}"
        missing.append("invoice number")

    lines, line_warnings = read_lines(text)
    result.warnings.extend(line_warnings)
    if not lines:
        missing.append("line items")

    invoice_date = to_date(find_field(text, "invoice_date", DATE_VALUE) or "")
    if invoice_date is None:
        missing.append("invoice date")

    # A due date is often absent on "due on receipt" invoices. The invoice
    # date is the honest stand-in, and we say that we used it.
    due_date = to_date(find_field(text, "due_date", DATE_VALUE) or "")
    if due_date is None and invoice_date is not None:
        due_date = invoice_date
        result.warnings.append("No due date found; the invoice date was used")
    elif due_date is None:
        missing.append("due date")

    try:
        total = to_money(total_text) if total_text else None
        if total is None:
            missing.append("total due")

        subtotal_text = find_field(text, "subtotal", MONEY)
        tax_text = find_field(text, "tax", MONEY)
        tax = to_money(tax_text) if tax_text else Decimal("0.00")
        if tax_text is None:
            result.warnings.append("No tax line found; treated as zero")

        if subtotal_text is not None:
            subtotal = to_money(subtotal_text)
        elif total is not None:
            subtotal = total - tax
            result.warnings.append("No subtotal found; taken as the total less tax")
        else:
            # With no total there is nothing to work back from, and adding
            # up lines that may themselves be missing would invent a figure.
            subtotal = None
            missing.append("subtotal")

        po_number = find_field(text, "po_number", TOKEN)
        if not po_number:
            # Not an error. The invoice is kept and the matching rules will
            # mark it PO_NOT_FOUND, which is what a reviewer needs to see.
            result.warnings.append("No purchase order number on this invoice")

        # Sums can only be checked when there are sums to check.
        if subtotal is not None and total is not None and lines:
            problems = check_arithmetic(lines, subtotal, tax, total)
        else:
            problems = []
        result.warnings.extend(problems)

        # Each gap costs as much confidence as a sum that does not add up:
        # a half-read invoice must never look as trustworthy as a whole one.
        confidence = max(1.0 - 0.15 * (len(problems) + len(missing)), 0.0)
        for gap in missing:
            result.warnings.append(f"Could not read the {gap} on this invoice")

        terms = PAYMENT_TERMS.search(text)

        result.invoice = Invoice(
            invoice_number=number,
            vendor=read_vendor(text),
            po_number=po_number,
            invoice_date=invoice_date,
            due_date=due_date,
            lines=lines,
            subtotal=subtotal,
            tax=tax,
            total_due=total,
            payment_terms=terms.group(1).strip()[:200] if terms else None,
            source_file=source_file,
            extraction_confidence=confidence,
            missing=missing,
        )
    except (ValueError, InvalidOperation, ValidationError) as e:
        result.errors.append(f"Invoice values are not valid: {e}")
    return result


def parse_invoice_pdf(content: bytes, source_file: str) -> InvoiceParseResult:
    try:
        reader = PdfReader(io.BytesIO(content))
        text = "\n".join(page.extract_text() or "" for page in reader.pages)
    except (PdfReadError, ValueError):
        return InvoiceParseResult(errors=["This file is not a readable PDF"])

    fingerprint = hashlib.sha256(content).hexdigest()

    if not text.strip():
        # A scan or a photograph: a picture of an invoice with no text in
        # it. Nothing can be read, but the document is real and somebody
        # has to look at it, so it is kept with every field named as a gap
        # rather than quietly dropped.
        return InvoiceParseResult(
            invoice=Invoice(
                invoice_number=f"UNREAD-{fingerprint[:10].upper()}",
                vendor="Unknown supplier",
                source_file=source_file,
                extraction_confidence=0.0,
                missing=[
                    "invoice number",
                    "invoice date",
                    "due date",
                    "line items",
                    "subtotal",
                    "total due",
                ],
            ),
            warnings=[
                "This PDF is a picture with no text in it, so nothing could "
                "be read from it. The file is kept and needs typing in by hand."
            ],
        )
    return parse_invoice_text(text, source_file, fingerprint)
