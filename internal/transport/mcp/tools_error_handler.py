"""Shared error handling decorator for MCP tools.

Provides a ``@safe_tool`` decorator that wraps tool functions with
standardised error handling. On failure it returns the sanitized
``ToolErrorEnvelope`` (W7 slice 7.1) so the LLM can reason about the error
without ever seeing bearer tokens, cookies, raw query strings, full upstream
bodies, or filesystem/stack paths.

The legacy ``error``/``message`` keys are preserved alongside the envelope for
one compatibility version.
"""

import functools
from typing import Any, Callable, Dict, Optional

import httpx

from internal.infra.finance_api.http_context import get_correlation_ids, get_http_metadata
from internal.infra.observability import get_logger
from internal.transport.mcp.tool_contract import build_error_envelope

logger = get_logger(__name__)

# Upstream path prefixes whose 403s may indicate a missing market-data
# entitlement/subscription. A route and status alone do not establish cause.
# 403s elsewhere (accounts, orders, watchlists,
# ...) are ordinary authorization failures and must not be diagnosed as
# entitlement problems.
_MARKET_DATA_PATH_PREFIXES = (
    "/v1/marketdata",
    "/v1/chart",
    "/v1/options",
    "/v1/stocks",
    "/v1/indices",
)


def _http_advisory(exc: httpx.HTTPStatusError) -> Optional[str]:
    """Return the hand-written recovery advisory for a 401/403, else ``None``.

    Reads ``exc.request.url.path`` — the path only, never the query string —
    purely to select between two constant strings. No upstream data is
    returned from here.
    """
    status = exc.response.status_code
    if status == 401:
        return (
            "Upstream authentication failed (token expired or invalid). "
            "The user needs to re-authenticate / reconnect the Aries "
            "account; retrying with the same credentials will not help."
        )
    if status == 403:
        if str(exc.request.url.path).startswith(_MARKET_DATA_PATH_PREFIXES):
            return (
                "Access denied by the upstream API. This market-data "
                "authorization failure may involve an entitlement/subscription "
                "or account/resource permissions. The HTTP status alone does "
                "not identify the cause. Retrying the same call will not help."
            )
        return (
            "Access denied by the upstream API (authorization failure "
            "for this account or resource). Retrying the same call "
            "will not help."
        )
    return None


def build_tool_error(exc: BaseException, tool: str, message: Optional[str] = None) -> Dict[str, Any]:
    """Build the sanitized error envelope for a failed tool call, and log it safely.

    This is the single error-construction site for MCP tools. It routes every
    exception — ``HTTPStatusError`` included — through
    :func:`build_error_envelope`, so the raw upstream body and the full request
    URL (which carries the query string and path identifiers) never reach the
    model or the log sink. ``retryable`` comes from the classifier, never from a
    hand-set constant.
    """
    corr = get_correlation_ids()
    envelope = build_error_envelope(
        exc=exc,
        http_meta=get_http_metadata(),
        message_safe=message,
    )

    is_http_status = isinstance(exc, httpx.HTTPStatusError)
    if is_http_status:
        advisory = _http_advisory(exc)
        if advisory is not None:
            envelope["reason"] = advisory

    # Codes and ids only. A redacted return value with an unredacted log is
    # not a fix — the old handler f-stringed the whole body in here. The ids are
    # logged here (and sent in _meta) but kept out of the envelope the model reads.
    logger.error(
        f"Error in {tool}: code={envelope.get('code')} "
        f"stage={envelope.get('failure_stage')} "
        f"http_status={envelope.get('http_status')} "
        f"request_id={corr.request_id if corr else None} "
        f"trace_id={corr.trace_id if corr else None}",
        exc_info=not is_http_status,
    )
    return envelope


def safe_tool(func: Callable) -> Callable:
    """Wrap an async MCP tool function with standard error handling.

    On success the original return value passes through unchanged.
    On failure a sanitized :class:`ToolErrorEnvelope` dict is returned (with
    legacy ``error``/``message`` keys preserved) so the LLM can reason about the
    error and decide how to recover.
    """

    @functools.wraps(func)
    async def wrapper(*args: Any, **kwargs: Any) -> Dict[str, Any]:
        try:
            return await func(*args, **kwargs)
        except Exception as e:
            return build_tool_error(e, func.__name__)

    return wrapper
