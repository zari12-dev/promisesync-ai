from fastapi import FastAPI, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

import app.models  # noqa: F401  (registers every table with SQLAlchemy)
from app.api.routes import (
    access,
    auth,
    connectors,
    documents,
    health,
    invoices,
    meetings,
    watchers,
    reference,
    stats,
    uploads,
)
from app.api.middleware import RequestLogging
from app.core.config import settings
from app.core.logging import configure as configure_logging

configure_logging()

app = FastAPI(title=settings.app_name, version="0.1.0")

# Outermost, so it sees every request including ones CORS rejects
app.add_middleware(RequestLogging)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.allowed_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    # A browser can only read these if they are named
    expose_headers=["X-Request-ID", "X-Total-Count", "X-Limit", "X-Offset", "X-Has-More"],
)

# Default error codes for statuses raised without one
DEFAULT_CODES = {
    400: "BAD_REQUEST",
    401: "NOT_AUTHENTICATED",
    403: "FORBIDDEN",
    404: "NOT_FOUND",
    409: "CONFLICT",
    422: "UNPROCESSABLE",
    429: "TOO_MANY_ATTEMPTS",
    502: "UPSTREAM_FAILED",
}


@app.exception_handler(HTTPException)
async def http_error(_request, exc: HTTPException) -> JSONResponse:
    """Every error leaves as {"detail": ..., "code": ...} (schemas/common.py)."""
    if isinstance(exc.detail, dict) and "code" in exc.detail:
        body = exc.detail
    else:
        body = {
            "detail": str(exc.detail),
            "code": DEFAULT_CODES.get(exc.status_code, "ERROR"),
        }
    return JSONResponse(status_code=exc.status_code, content=body, headers=exc.headers)


@app.exception_handler(RequestValidationError)
async def validation_error(_request, exc: RequestValidationError) -> JSONResponse:
    """Pydantic rejections get the same shape as every other error."""
    first = exc.errors()[0] if exc.errors() else {}
    field = ".".join(str(p) for p in first.get("loc", ())[1:]) or "request"
    return JSONResponse(
        status_code=422,
        content={
            "detail": f"{field}: {first.get('msg', 'is not valid')}",
            "code": "VALIDATION_ERROR",
        },
    )


app.include_router(health.router)
app.include_router(auth.router, prefix="/api")
app.include_router(access.router, prefix="/api")
app.include_router(connectors.router, prefix="/api")
app.include_router(documents.router, prefix="/api")
app.include_router(uploads.router, prefix="/api")
app.include_router(invoices.router, prefix="/api")
app.include_router(watchers.router, prefix="/api")
app.include_router(meetings.router, prefix="/api")
app.include_router(reference.router, prefix="/api")
app.include_router(stats.router, prefix="/api")
