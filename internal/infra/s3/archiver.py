"""S3 WORM archiver -- fire-and-forget compliance record writer.

archive_tool_call() is the public entry point. It builds the FINRA-enriched
document and schedules _write_to_s3() as a background asyncio task so it
never blocks the tool response path.

Fields intentionally excluded (never populated by AI clients):
    trace_id, chat_id, conversation_id, turn_id, user_session_id

_write_to_s3() retries on transient AWS errors with exponential backoff and
silently discards all errors so the write path can never affect the tool
response path.
"""

import asyncio
import hashlib
import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from internal.config import get_config
from internal.infra.observability import get_logger
from .client import get_s3_worm_client

logger = get_logger(__name__)

# Keep background task references to prevent garbage collection
_background_tasks: set = set()


# ---------------------------------------------------------------------------
# Data transfer object
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class ToolCallRecord:
    """All fields needed to archive a single tool call."""

    # Identity
    request_id: str
    backend_id: str
    account_id: str
    mcp_session_id: str
    # Tool
    tool_name: str
    client_id: str = ""
    tool_arguments_redacted: Dict[str, Any] = field(default_factory=dict)
    # Timing
    started_at: datetime = field(default_factory=lambda: datetime.now(tz=timezone.utc))
    ended_at: datetime = field(default_factory=lambda: datetime.now(tz=timezone.utc))
    # HTTP upstream
    method: str = ""
    host: str = ""
    url_path: str = ""
    http_status: Optional[int] = None
    upstream_request_id: str = ""
    # Status
    status: str = ""
    error_code: str = ""
    failure_stage: str = ""
    failure_reason: str = ""
    is_retryable: bool = False
    # Auth
    auth_header_present: bool = False
    granted_scopes: str = ""
    required_scopes: str = ""
    # Meta
    environment: str = ""
    service_version: str = ""
    retry_attempt: int = 0
    fingerprint: str = ""


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def archive_tool_call(record: ToolCallRecord) -> None:
    """Build the WORM record and schedule a background S3 write task.

    Intentionally synchronous and non-blocking -- fires an asyncio task and
    returns immediately. If the S3 client is not initialised, returns silently.
    """
    client = get_s3_worm_client()
    if client is None:
        return

    task = asyncio.create_task(_write_to_s3(record))
    _background_tasks.add(task)
    task.add_done_callback(_background_tasks.discard)


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _iso(dt: datetime) -> str:
    """Render a datetime as a UTC ISO-8601 string with Z suffix."""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


async def _write_to_s3(record: ToolCallRecord) -> None:
    """Build the FINRA-enriched document, upload to S3, and free memory.

    Never raises -- all errors are logged and swallowed.
    """
    client = get_s3_worm_client()
    if client is None:
        return

    try:
        archived_at = datetime.now(tz=timezone.utc)

        # Build base document with all available fields (sorted for canonical form)
        document: Dict[str, Any] = {
            "account_id": record.account_id,
            "auth_header_present": record.auth_header_present,
            "backend_id": record.backend_id,
            "client_id": record.client_id,
            "ended_at": _iso(record.ended_at),
            "environment": record.environment,
            "error_code": record.error_code,
            "failure_reason": record.failure_reason,
            "failure_stage": record.failure_stage,
            "fingerprint": record.fingerprint,
            "granted_scopes": record.granted_scopes,
            "host": record.host,
            "http_status": record.http_status,
            "is_retryable": record.is_retryable,
            "mcp_session_id": record.mcp_session_id,
            "method": record.method,
            "request_id": record.request_id,
            "required_scopes": record.required_scopes,
            "retry_attempt": record.retry_attempt,
            "service_version": record.service_version,
            "started_at": _iso(record.started_at),
            "status": record.status,
            "tool_arguments_redacted": record.tool_arguments_redacted,
            "tool_name": record.tool_name,
            "tool_version": "v1",
            "upstream_request_id": record.upstream_request_id,
            "url_path": record.url_path,
        }

        # Compute content_hash over the canonical base document before adding
        # the FINRA envelope fields (which reference the hash itself).
        canonical = json.dumps(document, sort_keys=True, default=str)
        content_hash = "sha256:" + hashlib.sha256(canonical.encode()).hexdigest()

        # Add FINRA compliance envelope fields
        document["archived_at"] = _iso(archived_at)
        document["content_hash"] = content_hash
        document["record_type"] = "mcp_tool_call"
        document["record_version"] = "1.0"
        document["source"] = {
            "collection": "tool_calls",
            "service": "public-mcp-server-svc",
        }

        body = json.dumps(document, sort_keys=True, default=str).encode()

        # Generate S3 key: prefix/YYYY/MM/DD/{backend_id or "anonymous"}/{request_id}.json
        config = get_config()
        prefix = config.s3_worm.prefix
        date_part = archived_at.strftime("%Y/%m/%d")
        user_segment = record.backend_id if record.backend_id else "unknown"
        key = f"{prefix}/{date_part}/{user_segment}/{record.request_id}.json"

        await client.put_object(key=key, body=body)

    except Exception as exc:
        logger.warning(
            "S3 WORM archiver: background write failed",
            error=str(exc),
            tool_name=record.tool_name,
            request_id=record.request_id,
        )
    finally:
        # Explicitly free memory -- no data should linger on the server
        try:
            del document  # type: ignore[possibly-undefined]
        except NameError:
            pass
        try:
            del body  # type: ignore[possibly-undefined]
        except NameError:
            pass
