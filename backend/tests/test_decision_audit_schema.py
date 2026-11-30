import pytest
from pydantic import ValidationError

from app.schemas.audit import AuditEvent, AuditEventType
from app.schemas.decision import DecisionAction, DecisionRequest


def test_decision_request_trims_the_call_note():
    req = DecisionRequest(
        action="approve_short_pay",
        call_note="   Tom confirmed 90 units and the $50 credit.   ",
    )

    assert req.action == DecisionAction.APPROVE_SHORT_PAY
    assert req.call_note == "Tom confirmed 90 units and the $50 credit."
    assert req.signed_off is False


def test_unknown_decision_action_is_rejected():
    with pytest.raises(ValidationError):
        DecisionRequest(action="approve_everything", call_note="Looks fine to me.")


def test_audit_event_for_acme_upload_is_valid():
    event = AuditEvent(
        event_type="DOCUMENT_UPLOADED",
        invoice_number="INV-2281",
        po_number="PO-104",
        message="invoice_INV-2281_PO-104.pdf uploaded",
        created_at="2026-11-30T10:00:00",
    )

    assert event.event_type == AuditEventType.DOCUMENT_UPLOADED
    assert event.actor == "system"
    assert event.details == {}


def test_unknown_audit_event_type_is_rejected():
    with pytest.raises(ValidationError):
        AuditEvent(
            event_type="INVOICE_DELETED",
            message="Should not exist",
            created_at="2026-11-30T10:00:00",
        )