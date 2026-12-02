"""HTTP request logging middleware.

Logs every HTTP request in structured JSON format, matching the Go service
log schema (level, timestamp, service, method, path, status, duration, etc.).

Requests to /health are suppressed to avoid log noise.
"""

import time
from typing import Any

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request

from internal.infra.observability.logger import get_logger
from internal.infra.observability.metrics import HTTP_REQUEST_DURATION, HTTP_REQUESTS_TOTAL

logger = get_logger(__name__)

# Paths whose request logs are suppressed.
_SILENT_PATHS = frozenset({"/health", "/metrics"})


class RequestLoggingMiddleware(BaseHTTPMiddleware):
    """Log every HTTP request with method, path, status, duration, and client info."""

    async def dispatch(self, request: Request, call_next: Any) -> Any:
        if request.url.path in _SILENT_PATHS:
            return await call_next(request)

        start = time.monotonic()
        response = await call_next(request)
        duration_s = time.monotonic() - start
        duration_ms = round(duration_s * 1000)

        # Prometheus metrics (in-memory, zero latency)
        status_str = str(response.status_code)
        HTTP_REQUEST_DURATION.labels(method=request.method, path=request.url.path, status_code=status_str).observe(duration_s)
        HTTP_REQUESTS_TOTAL.labels(method=request.method, path=request.url.path, status_code=status_str).inc()

        # Collect content-length if set by the response
        bytes_written = int(response.headers.get("content-length", 0))

        logger.info(
            "HTTP request",
            method=request.method,
            path=request.url.path,
            status=response.status_code,
            bytesWritten=bytes_written,
            duration=f"{duration_s:.6f}s",
            durationMs=duration_ms,
            remoteAddr=request.client.host if request.client else "",
            userAgent=request.headers.get("user-agent", ""),
            queryParams=str(request.query_params) if request.query_params else "",
        )

        return response
