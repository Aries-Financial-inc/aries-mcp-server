"""HTTP call metadata ContextVar for per-request upstream tracking.

Populated by api_request() in tools_common.py after each Finance API call.
Read by ToolCallTrackingMiddleware to capture upstream HTTP details for audit logging.
"""

from contextvars import ContextVar, Token
from dataclasses import dataclass
from datetime import datetime
from typing import Optional


@dataclass
class HttpCallMetadata:
    """Metadata captured from the most recent upstream Finance API call."""

    method: str = ""
    host: str = ""
    url_path: str = ""
    http_status: int | None = None
    upstream_request_id: str = ""
    error_code: str = ""
    failure_reason: str = ""
    is_retryable: bool = False


_http_call_metadata: ContextVar[HttpCallMetadata | None] = ContextVar(
    "http_call_metadata", default=None
)


def get_http_metadata() -> HttpCallMetadata | None:
    """Return the current request's HTTP call metadata, or None if not set."""
    return _http_call_metadata.get()


def set_http_metadata(meta: HttpCallMetadata) -> None:
    """Store HTTP call metadata for the current async context."""
    _http_call_metadata.set(meta)


def clear_http_metadata() -> None:
    """Clear HTTP call metadata for the current async context."""
    _http_call_metadata.set(None)


# ---------------------------------------------------------------------------
# Per-tool-call correlation identifiers (W7 slice 7.2)
# ---------------------------------------------------------------------------


@dataclass
class CorrelationIds:
    """Request/trace ids allocated at ``on_call_tool`` entry.

    ``request_id`` is unique per tool call; ``trace_id`` is the turn id when
    present (so every tool call in a turn shares it) or a generated id. Both are
    our own correlation values — never upstream data.
    """

    request_id: str
    trace_id: str


_correlation_ids: ContextVar[Optional[CorrelationIds]] = ContextVar(
    "correlation_ids", default=None
)


def set_correlation_ids(request_id: str, trace_id: str) -> Token:
    """Store the correlation ids for the current tool-call context.

    Returns the reset token; the caller MUST pass it to
    :func:`reset_correlation_ids` in a ``finally`` block.
    """
    return _correlation_ids.set(CorrelationIds(request_id=request_id, trace_id=trace_id))


def reset_correlation_ids(token: Token) -> None:
    """Restore the correlation ids to their pre-``set`` value."""
    _correlation_ids.reset(token)


def get_correlation_ids() -> Optional[CorrelationIds]:
    """Return the correlation ids for the current tool call, if allocated."""
    return _correlation_ids.get()


def clear_correlation_ids() -> None:
    """Reset the correlation ids at tool completion."""
    _correlation_ids.set(None)


# ---------------------------------------------------------------------------
# Per-tool-call result provenance for the reserved _meta channel (W7 slice 7.3)
# ---------------------------------------------------------------------------


@dataclass
class ToolProvenance:
    """Data source/as-of a tool observed, surfaced into the result ``_meta``."""

    source: Optional[str] = None
    as_of: Optional[str] = None
    # Retrieval evidence is distinct from the backend's observation timestamp.
    cache_status: Optional[str] = None
    fetched_at: Optional[str] = None
    completeness: Optional[dict] = None


_tool_provenance: ContextVar[Optional[ToolProvenance]] = ContextVar(
    "tool_provenance", default=None
)


def set_tool_provenance(source: Optional[str] = None, as_of: Optional[str] = None) -> None:
    """Record the resolved data source/as-of for the current tool call."""
    current = _tool_provenance.get() or ToolProvenance()
    current.source = source
    current.as_of = as_of
    _tool_provenance.set(current)


def start_tool_provenance() -> None:
    """Allocate a per-call collector shared by this call's child fetch tasks.

    ContextVars copy references into child tasks. Mutating this fresh collector
    lets gather() children report evidence without crossing request boundaries.
    Middleware clears it after the call on success, failure and cancellation.
    """
    _tool_provenance.set(ToolProvenance())


def record_cache_provenance(cache_status: str, fetched_at: Optional[datetime]) -> None:
    """Retain cache evidence even when a tool unpacks the pagination tuple."""
    current = _tool_provenance.get() or ToolProvenance()
    current.cache_status = cache_status
    current.fetched_at = fetched_at.isoformat().replace("+00:00", "Z") if fetched_at else None
    _tool_provenance.set(current)


def record_upstream_truncation(*, pages_walked: int, fetched_count: int) -> None:
    """Accumulate known incomplete retrievals without paths, cursors or IDs."""
    current = _tool_provenance.get() or ToolProvenance()
    datasets = list((current.completeness or {}).get("datasets", []))
    datasets.append({
        "pages_walked": pages_walked,
        "fetched_count": fetched_count,
        "reason": "upstream_page_cap",
    })
    current.completeness = {"truncated": True, "datasets": datasets}
    _tool_provenance.set(current)


def record_cached_completeness(completeness: Optional[dict]) -> None:
    """Replay only typed page-cap evidence retained with a cached dataset."""
    if not isinstance(completeness, dict) or completeness.get("truncated") is not True:
        return
    datasets = completeness.get("datasets")
    if not isinstance(datasets, list):
        return
    for dataset in datasets:
        if not isinstance(dataset, dict) or dataset.get("reason") != "upstream_page_cap":
            continue
        pages, count = dataset.get("pages_walked"), dataset.get("fetched_count")
        if type(pages) is int and type(count) is int and pages >= 0 and count >= 0:
            record_upstream_truncation(pages_walked=pages, fetched_count=count)


def get_tool_provenance() -> Optional[ToolProvenance]:
    """Return the provenance recorded by the current tool call, if any."""
    return _tool_provenance.get()


def clear_tool_provenance() -> None:
    """Reset the provenance at the start/end of each tool call."""
    _tool_provenance.set(None)
