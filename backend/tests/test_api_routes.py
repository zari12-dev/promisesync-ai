"""The HTTP surface: upload, queue, review, decision, audit and stats."""

import pytest

from tests.conftest import ALL_FILES, TEST_USER_NAME, upload_payload

GOOD_NOTE = "Called Tom at Acme and confirmed the shortfall and the credit."


def decision_body(**overrides):
    body = {
        "action": "approve_short_pay",
        "call_note": GOOD_NOTE,
        "signed_off": False,
        "dispute_email": None,
    }
    body.update(overrides)
    return body


# ---------- upload ----------

def test_uploading_the_real_files_produces_the_expected_verdicts(client):
    response = client.post("/api/uploads", files=upload_payload(ALL_FILES))

    assert response.status_code == 200
    body = response.json()
    assert [report["ok"] for report in body["reports"]] == [True] * 6
    assert body["invoices_touched"] == ["INV-2281", "INV-2285", "INV-2294"]

    statuses = {r["invoice_number"]: r["status"] for r in body["reports"] if r["invoice_number"]}
    assert statuses == {
        "INV-2281": "overbilled",
        "INV-2285": "verified",
        "INV-2294": "pending_review",
    }


def test_uploading_nothing_useful_is_rejected_per_file(client):
    response = client.post(
        "/api/uploads", files=[("files", ("notes.txt", b"hello", "text/plain"))]
    )

    assert response.status_code == 200
    report = response.json()["reports"][0]
    assert report["outcome"] == "rejected"
    assert report["kind"] == "unknown"


def test_an_empty_file_is_rejected_without_reaching_a_parser(client):
    response = client.post("/api/uploads", files=[("files", ("empty.csv", b"", "text/csv"))])

    report = response.json()["reports"][0]
    assert report["outcome"] == "rejected"
    assert report["errors"] == ["Empty file"]


def test_re_uploading_the_same_invoice_is_a_duplicate_not_an_error(loaded_client):
    response = loaded_client.post(
        "/api/uploads", files=upload_payload(["invoice_INV-2281_PO-104.pdf"])
    )

    assert response.status_code == 200
    report = response.json()["reports"][0]
    assert report["outcome"] == "duplicate"
    assert report["invoice_number"] == "INV-2281"


# ---------- the queue ----------

def test_the_queue_lists_the_worst_status_first(loaded_client):
    response = loaded_client.get("/api/invoices")

    assert response.status_code == 200
    assert [i["invoice_number"] for i in response.json()] == [
        "INV-2281",  # overbilled
        "INV-2294",  # pending review
        "INV-2285",  # verified
    ]


def test_money_crosses_the_wire_as_a_string_not_a_float(loaded_client):
    invoice = next(
        i for i in loaded_client.get("/api/invoices").json() if i["invoice_number"] == "INV-2281"
    )

    assert invoice["total_due"] == "1000.00"
    assert invoice["expected_amount"] == "850.00"
    assert invoice["variance"] == "150.00"


@pytest.mark.parametrize(
    "status, expected",
    [
        ("overbilled", ["INV-2281"]),
        ("verified", ["INV-2285"]),
        ("pending_review", ["INV-2294"]),
        ("resolved", []),
    ],
)
def test_the_queue_filters_by_status(loaded_client, status, expected):
    response = loaded_client.get("/api/invoices", params={"status": status})

    assert [i["invoice_number"] for i in response.json()] == expected


def test_an_unknown_status_is_refused_with_the_standard_error_shape(loaded_client):
    response = loaded_client.get("/api/invoices", params={"status": "sideways"})

    assert response.status_code == 422
    assert response.json()["code"] == "VALIDATION_ERROR"


def test_the_queue_searches_invoice_vendor_and_po(loaded_client):
    assert [i["invoice_number"] for i in loaded_client.get(
        "/api/invoices", params={"q": "delta"}
    ).json()] == ["INV-2294"]

    assert [i["invoice_number"] for i in loaded_client.get(
        "/api/invoices", params={"q": "PO-111"}
    ).json()] == ["INV-2285"]


# ---------- one invoice ----------

def test_the_review_page_gets_the_order_the_deals_and_the_arithmetic(loaded_client):
    body = loaded_client.get("/api/invoices/INV-2281").json()

    assert body["status"] == "overbilled"
    assert body["reason_code"] == "OVERBILLED"
    assert body["allowed_action"] == "approve_short_pay"
    assert body["purchase_order"]["po_number"] == "PO-104"
    assert len(body["lines"]) == 1
    assert len(body["deals"]) == 2
    assert all(deal["applicable"] for deal in body["deals"])

    # The breakdown has to add up for a reviewer reading it
    kinds = [step["kind"] for step in body["breakdown"]]
    assert kinds == ["base", "deduction", "deduction", "expected", "billed", "variance"]
    amounts = {step["kind"]: step["amount"] for step in body["breakdown"]}
    assert amounts["base"] == "1000.00"
    assert amounts["expected"] == "850.00"
    assert amounts["variance"] == "150.00"


def test_an_unconfirmed_deal_is_shown_but_not_counted(loaded_client):
    body = loaded_client.get("/api/invoices/INV-2294").json()

    assert body["reason_code"] == "UNCONFIRMED_DEAL"
    deal = body["deals"][0]
    assert deal["deal_type"] == "percent_discount"
    assert deal["applicable"] is False
    assert "hedged" in deal["reason"]
    # It is quoted word for word so a person can judge it
    assert "3%" in deal["quote"]


def test_a_missing_invoice_returns_the_standard_error_shape(client):
    response = client.get("/api/invoices/NOPE")

    assert response.status_code == 404
    assert response.json() == {
        "detail": "No invoice called NOPE.",
        "code": "INVOICE_NOT_FOUND",
    }


# ---------- decisions ----------

def test_recording_a_decision_returns_it_immediately(loaded_client):
    """Regression: the response used to come back with decision: null.

    The invoice was loaded before the decision existed and the session keeps
    objects after a commit, so the reply said no decision had been recorded.
    """
    response = loaded_client.post("/api/invoices/INV-2281/decision", json=decision_body())

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "resolved"
    assert body["has_decision"] is True
    assert body["allowed_action"] is None
    assert body["decision"]["action"] == "approve_short_pay"
    assert body["decision"]["decided_by"] == TEST_USER_NAME
    assert body["decision"]["from_status"] == "overbilled"
    assert body["decision"]["variance"] == "150.00"


def test_the_decision_is_still_there_on_the_next_request(loaded_client):
    loaded_client.post("/api/invoices/INV-2281/decision", json=decision_body())

    body = loaded_client.get("/api/invoices/INV-2281").json()
    assert body["status"] == "resolved"
    assert body["decision"]["call_note"] == GOOD_NOTE


def test_confirm_match_closes_a_pending_invoice(loaded_client):
    response = loaded_client.post(
        "/api/invoices/INV-2294/decision",
        json=decision_body(action="confirm_match"),
    )

    assert response.status_code == 200
    assert response.json()["decision"]["action"] == "confirm_match"


def test_a_second_decision_is_refused(loaded_client):
    loaded_client.post("/api/invoices/INV-2281/decision", json=decision_body())
    response = loaded_client.post("/api/invoices/INV-2281/decision", json=decision_body())

    assert response.status_code == 409
    assert response.json()["code"] == "DECISION_EXISTS"


def test_a_verified_invoice_needs_no_decision(loaded_client):
    response = loaded_client.post(
        "/api/invoices/INV-2285/decision",
        json=decision_body(action="confirm_match"),
    )

    assert response.status_code == 409
    assert response.json()["code"] == "NO_DECISION_NEEDED"


def test_the_wrong_action_for_the_status_is_refused(loaded_client):
    response = loaded_client.post(
        "/api/invoices/INV-2281/decision",
        json=decision_body(action="confirm_match"),
    )

    assert response.status_code == 422
    assert response.json()["code"] == "ACTION_NOT_ALLOWED"


@pytest.mark.parametrize("note", ["", "   ", "too short", "         x        "])
def test_a_short_call_note_is_refused(loaded_client, note):
    response = loaded_client.post(
        "/api/invoices/INV-2281/decision", json=decision_body(call_note=note)
    )

    assert response.status_code == 422
    assert response.json()["code"] == "CALL_NOTE_TOO_SHORT"


def test_a_refused_decision_leaves_the_invoice_alone(loaded_client):
    loaded_client.post("/api/invoices/INV-2281/decision", json=decision_body(call_note="nope"))

    body = loaded_client.get("/api/invoices/INV-2281").json()
    assert body["status"] == "overbilled"
    assert body["decision"] is None


# ---------- reference lists and stats ----------

def test_purchase_orders_and_deals_are_listed(loaded_client):
    assert len(loaded_client.get("/api/purchase-orders").json()) == 3
    assert len(loaded_client.get("/api/deals").json()) == 3
    assert len(loaded_client.get("/api/deals", params={"po_number": "PO-104"}).json()) == 2


def test_the_audit_trail_records_the_decision_against_the_reviewer(loaded_client):
    loaded_client.post("/api/invoices/INV-2281/decision", json=decision_body())

    events = loaded_client.get("/api/audit", params={"invoice_number": "INV-2281"}).json()
    kinds = [event["event_type"] for event in events]

    assert "DECISION_RECORDED" in kinds
    assert "STATUS_CHANGED" in kinds
    recorded = next(e for e in events if e["event_type"] == "DECISION_RECORDED")
    assert recorded["actor"] == TEST_USER_NAME
    assert recorded["details"]["action"] == "approve_short_pay"


def test_the_audit_trail_filters_by_event_type(loaded_client):
    events = loaded_client.get("/api/audit", params={"event_type": "DEAL_EXTRACTED"}).json()

    assert len(events) == 3
    assert {event["event_type"] for event in events} == {"DEAL_EXTRACTED"}


def test_stats_count_the_queue_and_the_money_at_risk(loaded_client):
    body = loaded_client.get("/api/stats").json()

    assert body == {
        "total_invoices": 3,
        # Counted over the whole organisation, not the window the queue loaded,
        # so the filter tabs stay truthful once there is more than one page
        "by_status": {
            "overbilled": 1,
            "pending_review": 1,
            "verified": 1,
            "resolved": 0,
        },
        "overbilled": 1,
        "pending_review": 1,
        "verified": 1,
        "resolved": 0,
        "open_reviews": 2,
        "purchase_orders": 3,
        "deals": 3,
        "total_billed": "6450.00",
        "overbilled_amount": "150.00",
        "recovered_amount": "0.00",
    }


def test_stats_count_what_was_recovered_once_a_decision_is_made(loaded_client):
    loaded_client.post("/api/invoices/INV-2281/decision", json=decision_body())

    body = loaded_client.get("/api/stats").json()
    assert body["resolved"] == 1
    assert body["overbilled"] == 0
    assert body["recovered_amount"] == "150.00"


def test_stats_on_an_empty_database_are_zeroes_not_nulls(client):
    body = client.get("/api/stats").json()

    assert body["total_invoices"] == 0
    assert body["total_billed"] == "0.00"
    assert body["overbilled_amount"] == "0.00"
