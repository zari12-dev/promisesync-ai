"""Keeping the evidence, producing the proof, and reading deals out of email."""

from email.message import EmailMessage

import pytest
from sqlalchemy import select

from app.models.document import DocumentRecord
from app.parsers.email_thread import parse_email_thread
from app.services import documents
from tests.conftest import ALL_FILES, TEST_USER_NAME, read_fixture, upload_payload


def build_email(
    *,
    sender: str = "sales@acme-supply.com",
    to: str = "buyer@example.com",
    subject: str = "Re: PO-104 delivery",
    body: str = (
        "Hi,\n\n"
        "Quick heads-up, we only have 90 units of Widget A in stock.\n"
        "I can apply a $50 late-delivery credit on the invoice.\n\n"
        "Regards,\nTom\n"
    ),
    date: str = "Tue, 05 Nov 2026 14:20:00 +0000",
) -> bytes:
    message = EmailMessage()
    message["From"] = sender
    message["To"] = to
    message["Subject"] = subject
    message["Date"] = date
    message.set_content(body)
    return message.as_bytes()


# ---------- keeping the file ----------

def test_every_uploaded_file_is_kept(loaded_client, session):
    """An audit trail that cannot produce the document is not much of a trail."""
    kept = list(session.scalars(select(DocumentRecord)))

    assert len(kept) == len(ALL_FILES)
    assert {d.filename for d in kept} == set(ALL_FILES)
    assert all(d.size_bytes > 0 for d in kept)
    assert all(d.content for d in kept)


def test_the_stored_bytes_are_exactly_what_was_uploaded(loaded_client, session):
    original = read_fixture("invoice_INV-2281_PO-104.pdf")

    kept = session.scalar(
        select(DocumentRecord).where(DocumentRecord.filename == "invoice_INV-2281_PO-104.pdf")
    )
    assert kept.content == original
    assert kept.file_hash == documents.digest(original)


def test_a_document_is_linked_to_what_it_became(loaded_client, session):
    kept = session.scalar(
        select(DocumentRecord).where(DocumentRecord.filename == "invoice_INV-2281_PO-104.pdf")
    )
    assert kept.invoice_number == "INV-2281"
    assert kept.po_number == "PO-104"
    assert kept.uploaded_by.full_name == TEST_USER_NAME


def test_the_same_file_twice_is_stored_once(loaded_client, session):
    before = len(list(session.scalars(select(DocumentRecord))))

    loaded_client.post("/api/uploads", files=upload_payload(["invoice_INV-2281_PO-104.pdf"]))

    assert len(list(session.scalars(select(DocumentRecord)))) == before


def test_a_rejected_file_is_still_kept(client, session):
    """The file someone needs to look at is often the one that failed."""
    broken = b"po_number,vendor\nnot,enough\n"
    response = client.post("/api/uploads", files=[("files", ("broken.csv", broken, "text/csv"))])

    assert response.json()["reports"][0]["ok"] is False
    assert session.scalar(select(DocumentRecord).where(DocumentRecord.filename == "broken.csv"))


def test_a_document_can_be_downloaded_byte_for_byte(loaded_client):
    listing = loaded_client.get("/api/documents").json()
    pdf = next(d for d in listing if d["filename"] == "invoice_INV-2281_PO-104.pdf")

    response = loaded_client.get(f"/api/documents/{pdf['id']}/download")

    assert response.status_code == 200
    assert response.content == read_fixture("invoice_INV-2281_PO-104.pdf")
    assert response.headers["content-type"] == "application/pdf"


def test_one_organisation_cannot_download_anothers_file(loaded_client, other_client):
    pdf = next(
        d for d in loaded_client.get("/api/documents").json()
        if d["filename"] == "invoice_INV-2281_PO-104.pdf"
    )

    assert other_client.get("/api/documents").json() == []
    assert other_client.get(f"/api/documents/{pdf['id']}/download").status_code == 404


def test_the_files_behind_one_invoice_are_listed(loaded_client):
    files = loaded_client.get("/api/invoices/INV-2281/documents").json()

    assert [f["filename"] for f in files] == ["invoice_INV-2281_PO-104.pdf"]


# ---------- the audit proof ----------

def test_the_proof_holds_everything_behind_the_invoice(loaded_client):
    body = loaded_client.get("/api/invoices/INV-2281/proof").json()

    assert body["generated_by"] == TEST_USER_NAME
    invoice = body["invoice"]
    assert invoice["invoice_number"] == "INV-2281"
    assert invoice["variance"] == "150.00"
    assert len(invoice["deals"]) == 2
    assert invoice["purchase_order"]["po_number"] == "PO-104"

    # The rules that produced the verdict travel with it
    assert body["rules"]["minimum_confidence"] == 0.9
    assert body["rules"]["signoff_above"] == "5000.00"

    # And the file it was all read from, with its hash
    assert body["documents"][0]["filename"] == "invoice_INV-2281_PO-104.pdf"
    assert len(body["documents"][0]["sha256"]) == 64

    assert [e["event_type"] for e in body["audit_trail"]]


def test_generating_a_proof_is_itself_recorded(loaded_client):
    loaded_client.get("/api/invoices/INV-2281/proof")

    events = loaded_client.get(
        "/api/audit", params={"event_type": "AUDIT_PROOF_GENERATED"}
    ).json()

    assert len(events) == 1
    assert events[0]["invoice_number"] == "INV-2281"
    assert events[0]["actor"] == TEST_USER_NAME


def test_the_html_proof_stands_on_its_own(loaded_client):
    """It has to still render years later, on a machine with no network."""
    response = loaded_client.get("/api/invoices/INV-2281/proof.html")

    assert response.status_code == 200
    page = response.text
    assert page.startswith("<!DOCTYPE html>")
    assert "INV-2281" in page
    assert "$50 late-delivery credit" in page  # the quote behind the deduction
    assert "850.00" in page and "150.00" in page

    # Nothing to fetch: no external stylesheet, script, image or font
    for tag in ("<script", "<img", "<link", "http://", "https://"):
        assert tag not in page


def test_a_proof_for_someone_elses_invoice_is_refused(loaded_client, other_client):
    assert other_client.get("/api/invoices/INV-2281/proof").status_code == 404


# ---------- deals written in an email ----------

def test_an_email_is_read_into_the_shape_the_extractor_knows():
    thread = parse_email_thread(build_email(), "offer.eml", "example.com")

    assert thread.ok
    assert thread.source.value == "email"
    assert thread.po_number == "PO-104"
    # The sender is not us, so they are the supplier side
    assert all(line.side == "supplier" for line in thread.lines)
    assert any("90 units" in line.text for line in thread.lines)


def test_our_own_domain_marks_the_buyer_side():
    thread = parse_email_thread(
        build_email(sender="me@example.com", to="sales@acme-supply.com"),
        "ours.eml",
        "example.com",
    )

    assert all(line.side == "buyer" for line in thread.lines)


def test_quoted_history_and_signatures_are_dropped():
    """Otherwise the same promise is found again in every reply that quotes it."""
    body = (
        "We can do a 3% discount.\n\n"
        "On Mon, someone wrote:\n"
        "> we only have 90 units of Widget A\n"
        "> and a $50 credit\n"
        "--\n"
        "Tom, Acme Supply\n"
    )
    thread = parse_email_thread(build_email(body=body), "reply.eml", "example.com")

    text = " ".join(line.text for line in thread.lines)
    assert "3% discount" in text
    assert "90 units" not in text
    assert "Acme Supply" not in text


def test_an_email_with_no_po_number_has_nothing_to_attach_to():
    thread = parse_email_thread(
        build_email(subject="Hello", body="We will send a $50 credit.\n"),
        "no-po.eml",
        "example.com",
    )

    assert thread.po_number is None


def test_a_file_that_is_not_an_email_is_rejected():
    thread = parse_email_thread(b"\x00\x01 not an email", "junk.eml", "example.com")

    assert not thread.ok


def test_uploading_an_email_saves_its_deals(client, session):
    client.post("/api/uploads", files=upload_payload(["po_export_ERP.csv"]))

    response = client.post(
        "/api/uploads", files=[("files", ("offer.eml", build_email(), "message/rfc822"))]
    )

    report = response.json()["reports"][0]
    assert report["kind"] == "email"
    assert report["ok"] is True
    assert report["po_numbers"] == ["PO-104"]
    assert report["deals_found"] >= 1

    deals = client.get("/api/deals", params={"po_number": "PO-104"}).json()
    assert any(d["deal_type"] == "credit" for d in deals)


def test_an_emailed_promise_is_shown_but_not_counted(client):
    """Nobody has agreed to it in writing, so a person decides.

    The extractor needs the buyer's acceptance near the promise, and a single
    email only carries one side of the conversation. That is the safe outcome,
    not a gap: the invoice lands in review rather than being auto-verified.
    """
    client.post("/api/uploads", files=upload_payload(["po_export_ERP.csv"]))
    client.post("/api/uploads", files=[("files", ("offer.eml", build_email(), "message/rfc822"))])

    deal = client.get("/api/deals", params={"po_number": "PO-104"}).json()[0]

    assert deal["applicable"] is False
    assert "never accepted" in deal["reason"]


@pytest.mark.parametrize("name", ["offer.eml", "OFFER.EML"])
def test_eml_is_recognised_whatever_the_case(client, name):
    response = client.post(
        "/api/uploads", files=[("files", (name, build_email(), "message/rfc822"))]
    )

    assert response.json()["reports"][0]["kind"] == "email"
