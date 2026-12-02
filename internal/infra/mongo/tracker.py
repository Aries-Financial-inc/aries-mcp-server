"""Tool-call document builder and fire-and-forget MongoDB writer.

track_tool_call() is the public entry point.  It builds the document and
schedules _write_document() as a background asyncio task so it never blocks
the tool response path.

_write_document() retries on transient pymongo errors with exponential
backoff and silently discards non-transient errors.
"""

import asyncio
import hashlib
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from pymongo.errors import (
    AutoReconnect,
    ConnectionFailure,
    NetworkTimeout,
    ServerSelectionTimeoutError,
)

from internal.config import get_config
from internal.infra.observability import get_logger
from internal.infra.observability.metrics import MONGO_WRITE_RETRIES, MONGO_WRITE_TOTAL
from .client import get_mongo_pool

logger = get_logger(__name__)

_TRANSIENT_ERRORS = (
    AutoReconnect,
    ConnectionFailure,
    NetworkTimeout,
    ServerSelectionTimeoutError,
)


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def track_tool_call(
    *,
    # Identity
    request_id: str,
    trace_id: str,
    backend_id: str,
    chat_id: str,
    conversation_id: str,
    user_session_id: str,
    turn_id: str,
    # Tool
    tool_name: str,
    tool_arguments_redacted: Dict[str, Any],
    # Timing
    started_at: datetime,
    ended_at: datetime,
    # HTTP upstream
    method: str,
    host: str,
    url_path: str,
    http_status: Optional[int],
    upstream_request_id: str,
    # Status
    status: str,
    error_code: str,
    failure_stage: str,
    failure_reason: str,
    is_retryable: bool,
    # Auth
    auth_header_present: bool,
    granted_scopes: str,
    required_scopes: str,
    # Meta
    environment: str,
    service_version: str,
    retry_attempt: int,
    fingerprint: Optional[str] = None,
) -> None:
    """Build the audit document and schedule a background write task.

    This function is intentionally synchronous and non-blocking -- it just
    fires an asyncio task and returns immediately.

    Args:
        fingerprint: Pre-computed fingerprint. If None, computed from tool_name/method/url_path.
    """
    pool = get_mongo_pool()
    if pool is None:
        return

    if fingerprint is None:
        fingerprint = _compute_fingerprint(tool_name, method, url_path)

    document: Dict[str, Any] = {
        # Identity
        "request_id": request_id,
        "trace_id": trace_id,
        "backend_id": backend_id,
        "chat_id": chat_id,
        "conversation_id": conversation_id,
        "user_session_id": user_session_id,
        "turn_id": turn_id,
        # Tool
        "tool_name": tool_name,
        "tool_version": "v1",
        "tool_arguments_redacted": tool_arguments_redacted,
        # Timing
        "started_at": started_at,
        "ended_at": ended_at,
        # HTTP upstream
        "method": method,
        "host": host,
        "url_path": url_path,
        "http_status": http_status,
        "upstream_request_id": upstream_request_id,
        # Status
        "status": status,
        "error_code": error_code,
        "failure_stage": failure_stage,
        "failure_reason": failure_reason,
        "is_retryable": is_retryable,
        # Auth
        "auth_header_present": auth_header_present,
        "granted_scopes": granted_scopes,
        "required_scopes": required_scopes,
        # Meta
        "environment": environment,
        "service_version": service_version,
        "retry_attempt": retry_attempt,
        "fingerprint": fingerprint,
    }

    asyncio.create_task(_write_document(document))


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _compute_fingerprint(tool_name: str, method: str, url_path: str) -> str:
    """SHA-256 hash of 'tool_name:method:url_path' for deduplication."""
    raw = f"{tool_name}:{method.upper()}:{url_path}"
    return hashlib.sha256(raw.encode()).hexdigest()


async def _write_document(document: Dict[str, Any]) -> None:
    """Insert a single document with exponential-backoff retry on transient errors.

    Never raises -- all errors are logged and swallowed so the write path can
    never affect the tool response path.
    """
    pool = get_mongo_pool()
    if pool is None:
        return

    config = get_config()
    max_retries = config.mongodb.max_retries
    base_delay = config.mongodb.retry_base_delay

    for attempt in range(max_retries + 1):
        try:
            async with pool.acquire():
                await pool.collection.insert_one(document)
            MONGO_WRITE_TOTAL.labels(result="success").inc()
            return
        except _TRANSIENT_ERRORS as exc:
            if attempt >= max_retries:
                MONGO_WRITE_TOTAL.labels(result="transient_failure").inc()
                logger.warning(
                    "MongoDB write failed after retries",
                    attempts=attempt + 1,
                    error=str(exc),
                    tool_name=document.get("tool_name"),
                )
                return
            MONGO_WRITE_RETRIES.inc()
            delay = min(base_delay * (2 ** attempt), 2.0)
            logger.debug(
                "MongoDB transient error, retrying",
                attempt=attempt + 1,
                delay=delay,
                error=str(exc),
            )
            await asyncio.sleep(delay)
        except Exception as exc:
            MONGO_WRITE_TOTAL.labels(result="permanent_failure").inc()
            logger.warning(
                "MongoDB write failed (non-transient)",
                error=str(exc),
                tool_name=document.get("tool_name"),
            )
            return
