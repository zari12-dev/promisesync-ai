"""One error shape for the whole API: {"detail": ..., "code": ...}."""

from fastapi import HTTPException

from app.schemas.common import ErrorResponse

# Used by every route's `responses=` so the shape shows up in /docs
ERROR_RESPONSES = {
    400: {"model": ErrorResponse},
    401: {"model": ErrorResponse},
    403: {"model": ErrorResponse},
    404: {"model": ErrorResponse},
    409: {"model": ErrorResponse},
    422: {"model": ErrorResponse},
    429: {"model": ErrorResponse},
}


def api_error(status_code: int, code: str, detail: str) -> HTTPException:
    """Raise this instead of a bare HTTPException so the body carries a code."""
    return HTTPException(status_code=status_code, detail={"detail": detail, "code": code})
