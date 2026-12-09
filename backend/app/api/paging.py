"""Paging the lists that grow without limit.

The queue, the audit trail and the documents all load every row today. That is
fine with four invoices and not fine with forty thousand — the database does
the work, the response is enormous, and the browser renders it all.

The window travels in the query string and the totals come back in headers, so
the responses stay plain arrays and nothing that already reads them breaks:

    X-Total-Count   how many rows match, ignoring the window
    X-Limit         how many were returned
    X-Offset        where this window started
    X-Has-More      "true" when another page exists
"""

from fastapi import Query
from sqlalchemy import Select, func, select
from sqlalchemy.orm import Session
from starlette.responses import Response

DEFAULT_LIMIT = 100
MAX_LIMIT = 500

# A browser can only read these when they are named here
EXPOSED = "X-Total-Count, X-Limit, X-Offset, X-Has-More"


def limit_param(default: int = DEFAULT_LIMIT) -> Query:
    return Query(default=default, ge=1, le=MAX_LIMIT, description="Rows to return")


def offset_param() -> Query:
    return Query(default=0, ge=0, description="Rows to skip")


def total_for(session: Session, statement: Select) -> int:
    """How many rows the query matches, before the window is applied.

    Counted over the query as a subquery, which keeps its WHERE clauses while
    dropping the ordering — a count does not care about order, and sorting the
    rows only to discard them is work for nothing.
    """
    return (
        session.scalar(
            select(func.count()).select_from(statement.order_by(None).subquery())
        )
        or 0
    )


def describe(response: Response, total: int, limit: int, offset: int, returned: int) -> None:
    """Tell the caller where they are in the list."""
    response.headers["X-Total-Count"] = str(total)
    response.headers["X-Limit"] = str(limit)
    response.headers["X-Offset"] = str(offset)
    response.headers["X-Has-More"] = "true" if offset + returned < total else "false"
