"""Two correctness fixes: pricing a shortfall, and an audit trail that holds.

Both are about a financial tool not producing a number it cannot stand behind,
and not claiming an integrity property the database does not enforce.
"""

from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import text

from app.rules import matching
from app.rules.matching import AmbiguousDeal
from app.schemas.common import DealType, InvoiceStatus, ReasonCode, SourceType
from app.schemas.deal import Deal
from app.schemas.invoice import Invoice, InvoiceLine
from app.schemas.purchase_order import PurchaseOrder, PurchaseOrderLine


def shortfall(delivered: int = 90) -> Deal:
    return Deal(
        po_number="PO-104",
        source=SourceType.TEAMS,
        source_file="call.vtt",
        meeting_at="2026-11-05T14:20:00",
        supplier_speaker="Tom",
        quote="we only have 90 units",
        deal_type=DealType.SHORTFALL,
        delivered_quantity=delivered,
        supplier_firm=True,
        buyer_accepted=True,
        confidence=0.98,
    )


def order(lines: list[PurchaseOrderLine] | None = None, total="1000.00") -> PurchaseOrder:
    return PurchaseOrder(
        po_number="PO-104",
        vendor="Acme",
        item="Widget A",
        quantity=100,
        unit_price=Decimal("10.00"),
        total_amount=Decimal(total),
        status="Open",
        created_date=date(2026, 10, 28),
        lines=lines or [],
    )


def line(description: str, quantity: int, price: str) -> PurchaseOrderLine:
    return PurchaseOrderLine(
        description=description,
        quantity=quantity,
        unit_price=Decimal(price),
        amount=(Decimal(price) * quantity).quantize(Decimal("0.01")),
    )


def invoice(total="1000.00") -> Invoice:
    return Invoice(
        invoice_number="INV-2281",
        vendor="Acme",
        po_number="PO-104",
        invoice_date=date(2026, 11, 10),
        due_date=date(2026, 12, 10),
        lines=[InvoiceLine(description="Widget A", quantity=100, unit_price=Decimal("10.00"), amount=Decimal(total))],
        subtotal=Decimal(total),
        tax=Decimal("0.00"),
        total_due=Decimal(total),
        source_file="inv.pdf",
        extraction_confidence=1.0,
    )


# ---------- pricing a shortfall ----------

def test_a_single_line_order_prices_the_shortfall_exactly():
    """The original behaviour, which was always correct for a one-line order."""
    assert matching.deal_deduction(shortfall(), order()) == Decimal("100.00")


def test_an_itemised_single_line_order_uses_that_line():
    po = order(lines=[line("Widget A", 100, "10.00")])

    assert matching.deal_deduction(shortfall(), po) == Decimal("100.00")


def test_a_multi_line_order_refuses_to_price_a_shortfall():
    """The bug: it used to multiply by the order's summary unit price.

    With three lines at different prices, "only 90 units" does not say which
    line it refers to. Any figure would be a guess, and this is a tool that
    decides payments.
    """
    po = order(
        lines=[
            line("Widget A", 100, "10.00"),
            line("Widget B", 40, "25.00"),
            line("Freight", 1, "150.00"),
        ],
        total="2150.00",
    )

    assert matching.deal_is_computable(shortfall(), po) is False
    with pytest.raises(AmbiguousDeal, match="cannot be priced"):
        matching.deal_deduction(shortfall(), po)


@pytest.mark.parametrize(
    "deal_type, kwargs, expected",
    [
        (DealType.CREDIT, {"amount": Decimal("50.00")}, Decimal("50.00")),
        (DealType.PERCENT_DISCOUNT, {"percent": Decimal("10")}, Decimal("215.00")),
    ],
)
def test_credits_and_discounts_stay_exact_on_a_multi_line_order(deal_type, kwargs, expected):
    """A flat credit and a percentage of the total need no line to be known."""
    po = order(
        lines=[line("A", 100, "10.00"), line("B", 40, "25.00"), line("F", 1, "150.00")],
        total="2150.00",
    )
    deal = Deal(
        po_number="PO-104",
        source=SourceType.TEAMS,
        source_file="call.vtt",
        meeting_at="2026-11-05T14:20:00",
        supplier_speaker="Tom",
        quote="agreed",
        deal_type=deal_type,
        supplier_firm=True,
        buyer_accepted=True,
        confidence=0.98,
        **kwargs,
    )

    assert matching.deal_is_computable(deal, po) is True
    assert matching.deal_deduction(deal, po) == expected


def test_an_unpriceable_deal_sends_the_invoice_to_a_person():
    po = order(
        lines=[line("A", 100, "10.00"), line("B", 40, "25.00")],
        total="2000.00",
    )

    result = matching.match_invoice(invoice("2000.00"), po, [shortfall()])

    assert result.status == InvoiceStatus.PENDING_REVIEW
    assert result.reason_code == ReasonCode.AMBIGUOUS_DEAL
    # No figure is offered, because none can be trusted
    assert result.expected_amount is None
    assert result.variance is None


def test_ambiguity_is_decided_before_overbilling():
    """Otherwise the invoice would be called overbilled on an unknown expected
    amount — a confident-looking accusation built on a missing deduction."""
    po = order(lines=[line("A", 100, "10.00"), line("B", 40, "25.00")], total="2000.00")

    result = matching.match_invoice(invoice("9999.00"), po, [shortfall()])

    assert result.reason_code == ReasonCode.AMBIGUOUS_DEAL


def test_an_unaccepted_shortfall_does_not_trigger_ambiguity():
    """It is not counted at all, so there is nothing to price."""
    po = order(lines=[line("A", 100, "10.00"), line("B", 40, "25.00")], total="2000.00")
    unaccepted = shortfall().model_copy(update={"buyer_accepted": False})

    result = matching.match_invoice(invoice("2000.00"), po, [unaccepted])

    assert result.reason_code == ReasonCode.UNCONFIRMED_DEAL


def test_the_expected_amount_never_silently_skips_a_deduction():
    """expected_amount leaves out what it cannot price, which is only safe
    because match_invoice refuses first. This pins that relationship."""
    po = order(lines=[line("A", 100, "10.00"), line("B", 40, "25.00")], total="2000.00")

    assert matching.ambiguous_deals(po, [shortfall()]) != []
    # The figure it would have produced ignores the shortfall entirely
    assert matching.expected_amount(po, [shortfall()]) == Decimal("2000.00")


# ---------- the audit trail holds ----------

def test_an_audit_row_cannot_be_changed(loaded_client, session):
    row_id = session.execute(text("select min(id) from audit_events")).scalar()

    with pytest.raises(Exception, match="append-only"):
        session.execute(
            text("update audit_events set message = 'tampered' where id = :id"),
            {"id": row_id},
        )
    session.rollback()

    still = session.execute(
        text("select message from audit_events where id = :id"), {"id": row_id}
    ).scalar()
    assert still != "tampered"


def test_an_audit_row_cannot_be_deleted(loaded_client, session):
    before = session.execute(text("select count(*) from audit_events")).scalar()

    with pytest.raises(Exception, match="append-only"):
        session.execute(text("delete from audit_events"))
    session.rollback()

    assert session.execute(text("select count(*) from audit_events")).scalar() == before


def test_audit_rows_can_still_be_added(loaded_client, session):
    """Append-only, not read-only: the app must keep recording."""
    before = session.execute(text("select count(*) from audit_events")).scalar()

    loaded_client.post(
        "/api/invoices/INV-2281/decision",
        json={"action": "approve_short_pay", "call_note": "Checked with the supplier."},
    )

    assert session.execute(text("select count(*) from audit_events")).scalar() > before


# ---------- the audit trail cannot be emptied ----------

def test_the_guard_refuses_truncate_on_postgres():
    """A row-level trigger never sees TRUNCATE.

    It empties the table without deleting a row as far as the trigger is
    concerned, and `TRUNCATE other_table CASCADE` reaches every table with a
    foreign key to it — so the trail could be emptied by someone who never
    named it. Only a statement-level trigger catches that.
    """
    from app.core.audit_guard import TABLE, create_statements

    statements = " ".join(create_statements("postgresql")).upper()

    assert "BEFORE TRUNCATE" in statements, "TRUNCATE is not refused"
    assert "FOR EACH STATEMENT" in statements, (
        "a TRUNCATE guard must be statement-level; a row-level trigger never fires"
    )
    assert f"{TABLE}_NO_TRUNCATE".upper() in statements


def test_the_guard_is_undone_cleanly():
    """Every trigger created must also be dropped, or a rollback leaves rubble."""
    from app.core.audit_guard import create_statements, drop_statements

    created = " ".join(create_statements("postgresql")).upper()
    dropped = " ".join(drop_statements("postgresql")).upper()

    for suffix in ("NO_UPDATE", "NO_DELETE", "NO_TRUNCATE"):
        if suffix in created:
            assert suffix in dropped, f"{suffix} is created but never dropped"


def test_sqlite_needs_no_truncate_guard():
    """SQLite has no TRUNCATE, and inventing one would fail to compile."""
    from app.core.audit_guard import create_statements

    statements = " ".join(create_statements("sqlite")).upper()

    assert "TRUNCATE" not in statements
    assert "BEFORE DELETE" in statements  # DELETE FROM is SQLite's equivalent
