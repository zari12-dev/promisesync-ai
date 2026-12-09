"""Request logging, and the id that ties a complaint to a log line."""

import logging
import time

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from app.core.logging import log, new_request_id, request_id

logger = logging.getLogger("promisesync.request")

# Noise, not signal: these are hit every few minutes by the keep-alive
QUIET_PATHS = {"/health", "/health/ready"}

HEADER = "X-Request-ID"


class RequestLogging(BaseHTTPMiddleware):
    """Logs one line per request, and never lets an exception leak detail.

    An unhandled error returns the same opaque shape as any other error, with
    the request id, so the person can quote it and we can find the traceback —
    without a stack trace being shown to whoever triggered it.
    """

    async def dispatch(self, request: Request, call_next) -> Response:
        # Honour an id from a proxy, so one request can be followed end to end
        incoming = request.headers.get(HEADER, "").strip()
        current = incoming[:64] if incoming else new_request_id()
        token = request_id.set(current)

        started = time.perf_counter()
        quiet = request.url.path in QUIET_PATHS

        try:
            response = await call_next(request)
        except Exception:
            elapsed = (time.perf_counter() - started) * 1000
            logger.exception(
                "unhandled error",
                extra={
                    "context": {
                        "method": request.method,
                        "path": request.url.path,
                        "ms": round(elapsed, 1),
                    }
                },
            )
            request_id.reset(token)
            return JSONResponse(
                status_code=500,
                content={
                    "detail": (
                        "Something went wrong at our end. Quote this reference if "
                        f"you get in touch: {current}"
                    ),
                    "code": "INTERNAL_ERROR",
                },
                headers={HEADER: current},
            )

        elapsed = (time.perf_counter() - started) * 1000
        response.headers[HEADER] = current

        if not quiet or response.status_code >= 400:
            log(
                logger,
                logging.WARNING if response.status_code >= 500 else logging.INFO,
                "request",
                method=request.method,
                path=request.url.path,
                status=response.status_code,
                ms=round(elapsed, 1),
            )

        request_id.reset(token)
        return response
