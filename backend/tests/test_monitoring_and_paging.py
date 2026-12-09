"""Two things you only miss once this is deployed: a trail to follow when
something goes wrong, and lists that do not grow without limit.
"""

import pytest
from fastapi import APIRouter

from app.api.middleware import HEADER
from app.main import app
from tests.conftest import ALL_FILES, upload_payload


# ---------- following one request ----------

def test_every_response_carries_a_request_id(anon_client):
    """What a person quotes when they report a problem."""
    response = anon_client.get("/health")

    assert response.headers[HEADER]
    assert len(response.headers[HEADER]) >= 8


def test_each_request_gets_its_own_id(anon_client):
    first = anon_client.get("/health").headers[HEADER]
    second = anon_client.get("/health").headers[HEADER]

    assert first != second


def test_an_id_from_a_proxy_is_kept(anon_client):
    """So one request can be followed across more than one service."""
    response = anon_client.get("/health", headers={HEADER: "from-the-proxy-123"})

    assert response.headers[HEADER] == "from-the-proxy-123"


def test_an_absurdly_long_id_is_trimmed(anon_client):
    response = anon_client.get("/health", headers={HEADER: "x" * 500})

    assert len(response.headers[HEADER]) == 64


def test_an_unhandled_error_tells_the_user_nothing_and_us_everything(anon_client, caplog):
    """A stack trace must never reach whoever triggered it."""
    router = APIRouter()

    @router.get("/boom-for-the-test")
    def boom() -> dict:
        raise RuntimeError("a secret detail that must not be shown")

    app.include_router(router)
    try:
        with caplog.at_level("ERROR"):
            response = anon_client.get("/boom-for-the-test")

        assert response.status_code == 500
        body = response.json()
        assert body["code"] == "INTERNAL_ERROR"
        # The caller gets a reference, not the reason
        assert "secret detail" not in response.text
        assert response.headers[HEADER] in body["detail"]
        # But we logged it
        assert "a secret detail that must not be shown" in caplog.text
    finally:
        app.router.routes = [
            r for r in app.router.routes
            if getattr(r, "path", None) != "/boom-for-the-test"
        ]


def test_the_error_shape_is_the_usual_one(anon_client):
    body = anon_client.get("/api/invoices").json()

    assert set(body) == {"detail", "code"}


# ---------- paging ----------

def test_the_queue_reports_how_many_there_are(loaded_client):
    response = loaded_client.get("/api/invoices")

    assert response.headers["X-Total-Count"] == "3"
    assert response.headers["X-Offset"] == "0"
    assert response.headers["X-Has-More"] == "false"
    assert len(response.json()) == 3


def test_a_window_returns_only_that_window(loaded_client):
    first = loaded_client.get("/api/invoices", params={"limit": 2})

    assert len(first.json()) == 2
    assert first.headers["X-Total-Count"] == "3"
    assert first.headers["X-Has-More"] == "true"

    rest = loaded_client.get("/api/invoices", params={"limit": 2, "offset": 2})

    assert len(rest.json()) == 1
    assert rest.headers["X-Has-More"] == "false"


def test_paging_keeps_the_worst_first_order(loaded_client):
    """The window is applied after sorting, not before."""
    whole = [i["invoice_number"] for i in loaded_client.get("/api/invoices").json()]
    page_one = [
        i["invoice_number"]
        for i in loaded_client.get("/api/invoices", params={"limit": 2}).json()
    ]
    page_two = [
        i["invoice_number"]
        for i in loaded_client.get("/api/invoices", params={"limit": 2, "offset": 2}).json()
    ]

    assert page_one + page_two == whole
    assert whole[0] == "INV-2281"  # overbilled still first


def test_paging_respects_the_filter(loaded_client):
    response = loaded_client.get("/api/invoices", params={"status": "overbilled"})

    assert response.headers["X-Total-Count"] == "1"


def test_the_audit_trail_pages_too(loaded_client):
    whole = loaded_client.get("/api/audit")
    total = int(whole.headers["X-Total-Count"])
    assert total > 2

    page = loaded_client.get("/api/audit", params={"limit": 2})

    assert len(page.json()) == 2
    assert page.headers["X-Total-Count"] == str(total)
    assert page.headers["X-Has-More"] == "true"


def test_an_offset_past_the_end_is_empty_not_an_error(loaded_client):
    response = loaded_client.get("/api/invoices", params={"offset": 9999})

    assert response.status_code == 200
    assert response.json() == []
    assert response.headers["X-Has-More"] == "false"


@pytest.mark.parametrize("params", [{"limit": 0}, {"limit": 10_000}, {"offset": -1}])
def test_an_impossible_window_is_refused(loaded_client, params):
    """A limit of a million is how one request takes the service down."""
    response = loaded_client.get("/api/invoices", params=params)

    assert response.status_code == 422


def test_the_browser_is_allowed_to_read_the_paging_headers():
    """Without expose_headers the frontend cannot see them at all."""
    from app.main import app as application

    cors = next(
        m for m in application.user_middleware if "CORSMiddleware" in str(m.cls)
    )
    exposed = cors.kwargs["expose_headers"]
    for header in ("X-Total-Count", "X-Has-More", "X-Request-ID"):
        assert header in exposed
