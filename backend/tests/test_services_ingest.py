"""The service layer: saving uploaded files and keeping match results current."""

from decimal import Decimal

import pytest
from sqlalchemy import func, select

from app.models.audit_event import AuditEventRecord
from app.models.deal import DealRecord
from app.models.decision import DecisionRecord
from app.models.invoice import InvoiceRecord
from app.models.purchase_order import PurchaseOrderRecord
from app.schemas.common import InvoiceStatus, ReasonCode
from app.services.ingest import (
    ingest_files,
    kind_of,
    recompute_match,
    save_deals,
    save_invoice,
    save_purchase_orders,
)
from tests.conftest import ALL_FILES, read_fixture

PO_CSV = "po_export_ERP.csv"
TEAMS = "transcript_teams_PO-104.vtt"
ZOOM = "transcript_zoom_PO-120.vtt"
INV_2281 = "invoice_INV-2281_PO-104.pdf"
INV_2285 = "invoice_INV-2285_PO-111.pdf"
INV_2294 = "invoice_INV-2294_PO-120.pdf"

BROKEN_CSV = (
    b"po_number,vendor,item,quantity,unit_price,total_amount,status,created_date\n"
    b"PO-999,Test Vendor,Thing,5,10.00,999.00,Open,2026-11-01\n"
)


def make_org(session):
    """A fresh organisation for a hand-rolled session."""
    from app.services.auth import create_organisation

    organisation = create_organisation(session, "Ingest Test Org")
    session.commit()
    return organisation


def count(session, model) -> int:
    return session.scalar(select(func.count()).select_from(model))


# ---------- routing files to parsers ----------

@pytest.mark.parametrize(
    "filename, expected",
    [
        ("po_export_ERP.csv", "purchase_orders"),
        ("PO_EXPORT.CSV", "purchase_orders"),
        ("transcript_teams_PO-104.vtt", "transcript"),
        ("invoice_INV-2281_PO-104.pdf", "invoice"),
        ("notes.txt", "unknown"),
        ("no-extension", "unknown"),
    ],
)
def test_kind_of_routes_by_extension(filename, expected):
    assert kind_of(filename) == expected


# ---------- purchase orders ----------

def test_save_purchase_orders_saves_every_row(session, org):
    report = save_purchase_orders(session, org.id, read_fixture(PO_CSV), PO_CSV)

    assert report.ok
    assert report.outcome == "saved"
    assert report.po_numbers == ["PO-104", "PO-111", "PO-120"]
    assert count(session, PurchaseOrderRecord) == 3

    po = session.scalar(
        select(PurchaseOrderRecord).where(PurchaseOrderRecord.po_number == "PO-104")
    )
    assert po.vendor == "Acme Wholesale Supply"
    assert po.quantity == 100
    assert po.total_amount == Decimal("1000.00")


def test_saving_the_same_export_twice_updates_and_does_not_duplicate(session, org):
    save_purchase_orders(session, org.id, read_fixture(PO_CSV), PO_CSV)
    report = save_purchase_orders(session, org.id, read_fixture(PO_CSV), PO_CSV)

    assert report.outcome == "updated"
    assert report.message.startswith("0 new")
    assert count(session, PurchaseOrderRecord) == 3


def test_a_csv_with_bad_totals_saves_nothing_and_reports_the_row(session, org):
    report = save_purchase_orders(session, org.id, BROKEN_CSV, "broken.csv")

    assert not report.ok
    assert report.outcome == "rejected"
    assert count(session, PurchaseOrderRecord) == 0
    assert report.errors == [
        "Row 2: total_amount 999.00 is not quantity x unit_price (50.00)"
    ]


# ---------- transcripts and deals ----------

def test_save_deals_reads_both_deals_out_of_the_teams_call(session, org):
    report = save_deals(session, org.id, read_fixture(TEAMS), TEAMS)

    assert report.ok
    assert report.deals_found == 2
    assert report.po_numbers == ["PO-104"]

    deals = list(session.scalars(select(DealRecord).order_by(DealRecord.id)))
    assert {d.deal_type for d in deals} == {"shortfall", "credit"}
    assert all(d.po_number == "PO-104" for d in deals)
    assert all(d.supplier_firm and d.buyer_accepted for d in deals)


def test_the_same_transcript_twice_saves_no_second_copy(session, org):
    save_deals(session, org.id, read_fixture(TEAMS), TEAMS)
    report = save_deals(session, org.id, read_fixture(TEAMS), TEAMS)

    assert report.outcome == "duplicate"
    assert "already on file" in report.message
    assert count(session, DealRecord) == 2


def test_the_zoom_call_deal_is_saved_but_hedged_and_only_softly_accepted(session, org):
    save_deals(session, org.id, read_fixture(ZOOM), ZOOM)

    deal = session.scalar(select(DealRecord))
    assert deal.deal_type == "percent_discount"
    assert deal.po_number == "PO-120"
    assert deal.supplier_firm is False  # "probably... let me check with finance"
    # "Sounds good. Please send the confirmation by email." approves of the
    # idea without committing to it, so it counts as a yes and costs enough
    # confidence that the deal still goes to a person.
    assert deal.buyer_accepted is True
    assert deal.confidence < 0.90


def test_a_file_that_is_not_webvtt_is_rejected(session, org):
    report = save_deals(session, org.id, b"just some notes\n", "notes.vtt")

    assert not report.ok
    assert report.outcome == "rejected"
    assert count(session, DealRecord) == 0


# ---------- invoices ----------

def test_save_invoice_stores_the_invoice_and_its_lines(session, org):
    report = save_invoice(session, org.id, read_fixture(INV_2281), INV_2281)

    assert report.ok
    assert report.outcome == "saved"
    assert report.invoice_number == "INV-2281"

    invoice = session.scalar(select(InvoiceRecord))
    assert invoice.po_number == "PO-104"
    assert invoice.total_due == Decimal("1000.00")
    assert invoice.file_hash  # the duplicate guard is filled in
    assert len(invoice.lines) == 1
    assert invoice.lines[0].description == "Widget A (Standard)"


def test_the_same_pdf_twice_is_recognised_as_a_duplicate(session, org):
    save_invoice(session, org.id, read_fixture(INV_2281), INV_2281)
    report = save_invoice(session, org.id, read_fixture(INV_2281), "renamed-copy.pdf")

    assert report.ok
    assert report.outcome == "duplicate"
    assert report.invoice_number == "INV-2281"
    assert count(session, InvoiceRecord) == 1


def test_an_unreadable_pdf_is_rejected(session, org):
    report = save_invoice(session, org.id, b"not a pdf at all", "broken.pdf")

    assert not report.ok
    assert report.outcome == "rejected"
    assert report.errors == ["This file is not a readable PDF"]
    assert count(session, InvoiceRecord) == 0


# ---------- matching ----------

@pytest.mark.parametrize(
    "pdf, status, reason, expected, variance",
    [
        (INV_2281, InvoiceStatus.OVERBILLED, ReasonCode.OVERBILLED, "850.00", "150.00"),
        (INV_2285, InvoiceStatus.VERIFIED, None, "4200.00", "0.00"),
        (INV_2294, InvoiceStatus.PENDING_REVIEW, ReasonCode.UNCONFIRMED_DEAL, "1250.00", "0.00"),
    ],
)
def test_saved_data_reaches_the_same_verdict_as_the_rules(
    session, org, pdf, status, reason, expected, variance
):
    """The database round trip must not change what the rules decide."""
    save_purchase_orders(session, org.id, read_fixture(PO_CSV), PO_CSV)
    save_deals(session, org.id, read_fixture(TEAMS), TEAMS)
    save_deals(session, org.id, read_fixture(ZOOM), ZOOM)
    save_invoice(session, org.id, read_fixture(pdf), pdf)

    invoice = session.scalar(select(InvoiceRecord))
    recompute_match(session, invoice)

    assert invoice.status == status.value
    assert invoice.reason_code == (reason.value if reason else None)
    assert invoice.expected_amount == Decimal(expected)
    assert invoice.variance == Decimal(variance)


def test_an_invoice_with_no_purchase_order_waits_for_a_person(session, org):
    save_invoice(session, org.id, read_fixture(INV_2281), INV_2281)

    invoice = session.scalar(select(InvoiceRecord))
    recompute_match(session, invoice)

    assert invoice.status == InvoiceStatus.PENDING_REVIEW.value
    assert invoice.reason_code == ReasonCode.PO_NOT_FOUND.value
    assert invoice.expected_amount is None
    assert invoice.variance is None


def test_a_resolved_invoice_is_never_rematched(session, org):
    """A decision is final: later uploads must not move the invoice again."""
    save_purchase_orders(session, org.id, read_fixture(PO_CSV), PO_CSV)
    save_invoice(session, org.id, read_fixture(INV_2281), INV_2281)

    invoice = session.scalar(select(InvoiceRecord))
    invoice.status = InvoiceStatus.RESOLVED.value
    invoice.expected_amount = Decimal("850.00")
    session.flush()

    recompute_match(session, invoice)

    assert invoice.status == InvoiceStatus.RESOLVED.value
    assert invoice.expected_amount == Decimal("850.00")


# ---------- the whole upload ----------

def test_ingest_reads_orders_and_calls_before_invoices_whatever_the_order(new_session):
    """Invoices are matched against data that is already saved."""
    session = new_session()
    org = make_org(session)
    files = [(name, read_fixture(name)) for name in reversed(ALL_FILES)]

    response = ingest_files(session, org.id, files)

    assert [report.ok for report in response.reports] == [True] * 6
    assert response.invoices_touched == ["INV-2281", "INV-2285", "INV-2294"]

    # Each report carries the status the invoice actually ended up with
    by_invoice = {r.invoice_number: r.status for r in response.reports if r.invoice_number}
    assert by_invoice == {
        "INV-2281": InvoiceStatus.OVERBILLED,
        "INV-2285": InvoiceStatus.VERIFIED,
        "INV-2294": InvoiceStatus.PENDING_REVIEW,
    }
    session.close()

    # And it is really on disk, not just in that session
    check = new_session()
    assert count(check, InvoiceRecord) == 3
    assert count(check, PurchaseOrderRecord) == 3
    assert count(check, DealRecord) == 3
    assert count(check, DecisionRecord) == 0
    check.close()


def test_ingest_writes_an_audit_line_for_every_step(new_session):
    session = new_session()
    org = make_org(session)
    ingest_files(session, org.id, [(name, read_fixture(name)) for name in ALL_FILES])

    kinds = [
        event_type
        for (event_type,) in session.execute(select(AuditEventRecord.event_type)).all()
    ]
    assert kinds.count("DOCUMENT_UPLOADED") == 6  # 1 csv + 2 calls + 3 invoices
    assert kinds.count("DEAL_EXTRACTED") == 3
    assert kinds.count("MATCH_COMPUTED") == 3
    assert "STATUS_CHANGED" in kinds
    session.close()


def test_an_unsupported_file_is_reported_not_crashed(new_session):
    session = new_session()
    org = make_org(session)
    response = ingest_files(session, org.id, [("notes.txt", b"hello")])

    report = response.reports[0]
    assert report.kind == "unknown"
    assert report.outcome == "rejected"
    assert report.errors == ["Unsupported file type"]
    session.close()


# ---------- what a file is called has nothing to do with what is in it ----------

@pytest.mark.parametrize(
    "filename",
    [
        "chair-invoice.pdf",            # named after the thing bought
        "quickbook invoice.pdf",        # a space, and the name of another system
        "INVOICE_FINAL (2).PDF",        # upper case extension, brackets
        "فیکٹری بل.pdf",                 # not written in English
        "....pdf",                      # no name to speak of
    ],
)
def test_an_invoice_is_read_whatever_the_file_is_called(session, org, filename):
    """Suppliers name their files anything. The invoice number comes from
    inside the document, so the name outside it must not decide anything."""
    report = save_invoice(session, org.id, read_fixture(INV_2285), filename)

    assert report.ok, report.errors
    assert report.outcome == "saved"
    assert report.invoice_number == "INV-2285"
    assert report.po_numbers == ["PO-111"]


def test_a_renamed_copy_is_still_the_same_invoice(session, org):
    """Renaming a file does not make it a second invoice — the bytes decide.
    This is why a re-upload under a new name looks like "nothing happened":
    it was recognised, not ignored, and the report says so."""
    save_invoice(session, org.id, read_fixture(INV_2285), "chair-invoice.pdf")
    again = save_invoice(session, org.id, read_fixture(INV_2285), "chair-invoice-v2.pdf")

    assert again.outcome == "duplicate"
    assert "already on file as INV-2285" in again.message
    assert count(session, InvoiceRecord) == 1
