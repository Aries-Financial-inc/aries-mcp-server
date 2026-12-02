"""Common utilities for MCP Tools.

This module contains shared utilities, constants, and helper functions
used across all tool modules.
"""

import time as _time
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import quote
from zoneinfo import ZoneInfo
from internal.config import get_config
import httpx

from internal.infra.observability import get_logger
from internal.infra.observability.metrics import UPSTREAM_REQUEST_DURATION, UPSTREAM_REQUESTS_TOTAL
from internal.infra.finance_api import get_http_client
from internal.infra.finance_api.http_context import HttpCallMetadata, set_http_metadata
from internal.transport.mcp.formatters.chart_hints import DataCategory, with_chart_hints
from internal.transport.mcp.output_formats import format_output as _format_output
from .server import mcp

# search_web disabled — Tavily availability probe had no other consumer.
# try:
#     from tavily import TavilyClient
#     TAVILY_AVAILABLE = True
# except ImportError:
#     TAVILY_AVAILABLE = False

logger = get_logger(__name__)


@dataclass
class RequestContext:
    """Identity and session ids for one MCP request (all optional)."""

    bearer_token: Optional[str] = None
    account_id: Optional[str] = None
    mcp_session_id: Optional[str] = None
    user_session_id: Optional[str] = None
    user_id: Optional[str] = None
    chat_id: Optional[str] = None
    conversation_id: Optional[str] = None
    turn_id: Optional[str] = None


def get_request_context() -> RequestContext:
    """Synchronous snapshot of the current request's identity from FastMCP.

    Header and auth-context reads only; never raises. Credential resolution for
    upstream calls still goes through get_credentials_from_context().
    """
    ctx = RequestContext()
    try:
        from fastmcp.server.dependencies import get_access_token, get_context, get_http_headers
    except ImportError:
        return ctx
    try:
        access_token = get_access_token()
        if access_token and access_token.token:
            ctx.bearer_token = access_token.token
    except Exception:
        pass
    try:
        ctx.mcp_session_id = getattr(get_context(), "session_id", None)
    except Exception:
        pass
    try:
        headers = get_http_headers() or {}
    except Exception:
        headers = {}
    ctx.account_id = (headers.get("x-account-id") or "").strip() or None
    ctx.user_session_id = (headers.get("x-user-session-id") or "").strip() or None
    ctx.user_id = (headers.get("x-user-id") or "").strip() or None
    ctx.chat_id = (headers.get("x-chat-id") or "").strip() or None
    ctx.conversation_id = (headers.get("x-conversation-id") or "").strip() or None
    ctx.turn_id = (headers.get("x-turn-id") or "").strip() or None
    return ctx


def format_error_response(
    message: str,
    output_type: int = 0,
    title: str = "Message",
) -> Dict[str, Any]:
    """
    Return a tool response in the requested output_type for an error or empty-state message.
    Keeps the tool contract (markdown / viz-json / chart) so callers get a consistent shape.
    """
    table = {
        "type": "table",
        "title": title,
        "data": {"headers": ["Message"], "rows": [[message]]},
    }
    viz = with_chart_hints(table, DataCategory.KEY_VALUE)
    return _format_output(viz, output_type)


async def get_credentials_from_context() -> Tuple[Optional[str], Optional[str], Optional[str], Optional[str]]:
    """
    Get credentials and session IDs for Aries API calls.

    When OAuth is enabled, uses the upstream token from the auth context (the
    token obtained from Aries). The client sends the proxy's JWT; we must
    use the swapped upstream token for Aries - never the proxy JWT.

    Fallback: X-Account-ID header, env token (dev only).

    Returns:
        Tuple of (bearer_token, account_id, mcp_session_id, user_session_id) - any may be None
    """
    bearer_token: Optional[str] = None
    account_id: Optional[str] = None
    mcp_session_id: Optional[str] = None
    user_session_id: Optional[str] = None

    try:
        from fastmcp.server.dependencies import get_access_token, get_http_headers, get_context

        # 1. Get MCP session ID from context
        try:
            ctx = get_context()
            if ctx and hasattr(ctx, 'session_id'):
                mcp_session_id = ctx.session_id
                logger.debug("Got MCP session_id from context")
        except Exception as e:
            logger.debug("Could not get MCP session_id from context")

        # 2. Prefer auth context - OAuthProxy swaps proxy JWT for upstream token
        access_token = get_access_token()
        if access_token and access_token.token:
            bearer_token = access_token.token
            # account_id from token claims (Aries may include it)
            claims = getattr(access_token, "claims", None) or {}
            account_id = (
                claims.get("account_id")
                or claims.get("accountId")
                or claims.get("acct")
            )
            if account_id is not None:
                account_id = str(account_id)
            logger.debug("Using upstream token from auth context for Aries API")

        # 3. Fallback: headers only when OAuth disabled (never use proxy JWT for Aries)
        headers = get_http_headers()
        config = get_config()
        if not bearer_token and not config.oauth.enabled:
            auth_header = headers.get("authorization") or headers.get("Authorization")
            if auth_header:
                token = auth_header.strip()
                if token.lower().startswith("bearer "):
                    token = token[7:].strip()
                bearer_token = token
        elif not bearer_token and config.oauth.enabled:
            logger.warning(
                "OAuth enabled but no upstream token in auth context - Aries API calls will fail (401)"
            )
        if not account_id:
            account_id = headers.get("x-account-id") or headers.get("X-Account-ID")
            if account_id:
                account_id = account_id.strip()
        
        # 4. Get user_session_id from incoming header (if client sends it)
        user_session_id = headers.get("x-user-session-id") or headers.get("X-User-Session-ID")
        if user_session_id:
            user_session_id = user_session_id.strip()
            
    except Exception as e:
        logger.error("Error getting credentials", error=str(e), exc_info=True)

    return bearer_token, account_id, mcp_session_id, user_session_id


class ShortSellingUnknown(RuntimeError):
    """The permission could not be read, so a stock order must not be sent."""


def _short_selling_unknown(account_id: str, reason: str, level: str = "warning") -> ShortSellingUnknown:
    """Log the unknown outcome as the one short_selling_resolved line and return the error to raise."""
    getattr(logger, level)(
        "short_selling_resolved", account_id=account_id, result="unknown", reason=reason,
    )
    return ShortSellingUnknown(reason)


async def get_short_selling_enabled(account_id: str) -> bool:
    """Whether the account may short, from the account detail API.

    Raises ShortSellingUnknown when it cannot be read.
    """
    if not account_id:
        raise _short_selling_unknown(account_id, "no_account_id")
    path = f"/v1/users/me/accounts/{quote(account_id, safe='')}"
    try:
        response = await api_request("GET", path, params={"carrying_firm": "APEX"})
    except Exception as exc:
        raise _short_selling_unknown(account_id, f"request_failed:{type(exc).__name__}") from exc

    status = response.status_code
    if status == 404:
        # Not an Apex account the user owns; the order would fail downstream anyway.
        logger.info("short_selling_resolved", account_id=account_id, result="off")
        return False
    if status == 400:
        # The account id or query is built by us, so a 400 is a bug on our side.
        raise _short_selling_unknown(account_id, "http_400", level="error")
    if status != 200:
        raise _short_selling_unknown(account_id, f"http_{status}")
    try:
        body = response.json()
    except ValueError as exc:
        raise _short_selling_unknown(account_id, "invalid_json") from exc
    if not isinstance(body, dict):
        raise _short_selling_unknown(account_id, "unexpected_body")
    sterling_available = body.get("sterling_data_available")
    if not isinstance(sterling_available, bool):
        raise _short_selling_unknown(account_id, "missing_sterling_data_available")
    if not sterling_available:
        raise _short_selling_unknown(account_id, "sterling_data_unavailable")
    enabled = body.get("short_selling_enabled")
    if not isinstance(enabled, bool):
        raise _short_selling_unknown(account_id, "missing_short_selling_enabled")
    result = "on" if enabled else "off"
    logger.info("short_selling_resolved", account_id=account_id, result=result)
    return enabled


async def get_client() -> httpx.AsyncClient:
    """
    Get an HTTP client configured for Finance API calls.
    
    This is the primary function tools should use to get an HTTP client.
    It handles:
    - Extracting credentials from the MCP context (bearer token, account ID)
    - Extracting session IDs (mcp_session_id, user_session_id)
    - Creating/reusing a pooled HTTP client with all required headers
    
    Returns:
        Configured httpx.AsyncClient ready for Finance API calls
    
    Example:
        client = await get_client()
        response = await client.get("/v1/market/gainers")
    """
    bearer_token, account_id, mcp_session_id, user_session_id = await get_credentials_from_context()
    return await get_http_client(
        bearer_token=bearer_token,
        account_id=account_id,
        mcp_session_id=mcp_session_id,
        user_session_id=user_session_id,
    )


async def api_request(
    method: str,
    path: str,
    **kwargs: Any
) -> httpx.Response:
    """
    Make an API request with credentials from the current MCP context.
    
    This is the primary function tools should use for Finance API calls.
    It handles credential extraction, client pooling, and header injection
    in a single call.  After each call it records HttpCallMetadata into a
    ContextVar so that ToolCallTrackingMiddleware can audit the upstream HTTP
    details without being in the call stack.
    
    Args:
        method: HTTP method (GET, POST, PUT, DELETE)
        path: API endpoint path (e.g., "/v1/equity/top-gainers")
        **kwargs: Additional arguments (params, json, data, etc.)
    
    Returns:
        httpx.Response from the Finance API
    
    Example:
        response = await api_request("GET", "/v1/equity/top-gainers", params={"limit": 10})
        response.raise_for_status()
        data = response.json()
    """
    client = await get_client()
    error_code = ""
    failure_reason = ""
    is_retryable = False
    response: Optional[httpx.Response] = None
    _start = _time.monotonic()
    try:
        response = await client.request(method, path, **kwargs)
        if response.status_code >= 400:
            error_code = f"HTTP_{response.status_code}"
            failure_reason = response.text[:200] if response.text else ""
            is_retryable = response.status_code in (429, 500, 502, 503, 504)
        return response
    except httpx.TimeoutException as exc:
        error_code = "TIMEOUT"
        failure_reason = str(exc)
        is_retryable = True
        raise
    except httpx.NetworkError as exc:
        error_code = "NETWORK_ERROR"
        failure_reason = str(exc)
        is_retryable = True
        raise
    except Exception as exc:
        error_code = type(exc).__name__
        failure_reason = str(exc)
        raise
    finally:
        try:
            if response is not None:
                set_http_metadata(HttpCallMetadata(
                    method=method.upper(),
                    host=str(response.url.host),
                    url_path=str(response.url.path),
                    http_status=response.status_code,
                    upstream_request_id=response.headers.get("x-request-id", ""),
                    error_code=error_code,
                    failure_reason=failure_reason,
                    is_retryable=is_retryable,
                ))
            else:
                set_http_metadata(HttpCallMetadata(
                    method=method.upper(),
                    host="",
                    url_path=path,
                    http_status=None,
                    upstream_request_id="",
                    error_code=error_code,
                    failure_reason=failure_reason,
                    is_retryable=is_retryable,
                ))
            # Prometheus metrics (in-memory, zero latency)
            _elapsed = _time.monotonic() - _start
            _status_str = str(response.status_code) if response is not None else "0"
            UPSTREAM_REQUEST_DURATION.labels(method=method.upper(), path=path, status_code=_status_str).observe(_elapsed)
            UPSTREAM_REQUESTS_TOTAL.labels(method=method.upper(), path=path, status_code=_status_str, error_code=error_code).inc()
        except Exception:
            pass


async def get_symbol_cusip(symbol: str) -> Optional[str]:
    """
    Get CUSIP for a symbol via the company profile API (GET /v1/company/profile).
    Uses current request context (bearer token, account id, etc.) via api_request.

    Args:
        symbol: The trading symbol (e.g., AAPL, MSFT)

    Returns:
        The CUSIP string (e.g. "037833100" for AAPL), or None when the profile
        has no CUSIP. An upstream error raises: the caller's safe_tool reports
        it as a failed call, not as "not found" (plan 41/22 F1).

    Example:
        cusip = await get_company_profile("AAPL")
        # Returns "037833100" for Apple Inc.
    """
    response = await api_request("GET", "/v1/company/profile", params={"symbol": symbol})
    response.raise_for_status()  # propagates to the tool's safe_tool
    data = response.json()
    cusip = data.get("cusip")
    return str(cusip).strip() if cusip else None

async def get_cik_for_symbol(symbol: str) -> Optional[str]:
    """
    Get the CIK (Central Index Key) for a given stock symbol.

    Fetches SEC filings for the symbol and extracts the CIK from the first filing.

    Args:
        symbol: The trading symbol (e.g., AAPL, MSFT, QNCX)

    Returns:
        The CIK as a string, or None when the filings response is empty. An
        upstream error raises (plan 41/22 F1); it is never reported as "not found".

    Example:
        cik = await get_cik_for_symbol("AAPL")
        # Returns "320193" for Apple Inc.
    """
    response = await api_request("GET", "/v1/filings/sec", params={"symbol": symbol})
    response.raise_for_status()  # propagates to the tool's safe_tool
    data = response.json()

    filings = data.get("filings", [])
    if filings and len(filings) > 0:
        return filings[0].get("cik")

    logger.warning(f"No filings found for symbol {symbol}")
    return None


async def get_cik_for_symbol_alpha_vantage(symbol: str) -> Optional[str]:
    """
    Get the CIK (Central Index Key) for a given stock symbol via Alpha Vantage OVERVIEW.

    API key is read from config (ALPHA_VANTAGE_API_KEY). Returns only the CIK string.

    Args:
        symbol: The trading symbol (e.g., AAPL, MSFT)

    Returns:
        The CIK as a string, or None if not found, missing API key, or on error.

    Example:
        cik = await get_cik_for_symbol_alpha_vantage("AAPL")
        # Returns "320193" for Apple Inc.
    """
    config = get_config()
    api_key = config.alpha_vantage.api_key
    if not api_key:
        logger.warning("Alpha Vantage API key not configured (ALPHA_VANTAGE_API_KEY)")
        return None
    params = {"function": "OVERVIEW", "symbol": symbol, "apikey": api_key}
    async with httpx.AsyncClient(
        base_url=config.alpha_vantage.base_url,
        timeout=config.http_client.timeout,
    ) as client:
        response = await client.get("", params=params)
        response.raise_for_status()  # a failing call raises, as the SEC lookups do (plan 41/22 D-AV)
        data = response.json()
    cik = data.get("CIK")
    if cik is not None:
        return str(cik).strip() or None
    logger.warning(f"No CIK in Alpha Vantage response for symbol {symbol}")
    return None


def resolve_order(order: Optional[str], sort: Optional[str]) -> Tuple[str, Optional[str]]:
    """Direction for newest-first rows, and the sort to forward upstream (plan 41/21 F2).

    A bare asc or desc in sort is read as order. A field name in sort is forwarded unchanged.
    """
    if sort and sort.strip().lower() in ("asc", "desc"):
        order, sort = sort, None
    direction = (order or "desc").strip().lower()
    if direction not in ("asc", "desc"):
        raise ValueError("order must be 'asc' or 'desc'")
    return direction, (sort or None)


# Upstream chart/scan/indicator endpoints document resolutions as
# "1", "5", "15", "60", "D", "W", "M" — but callers commonly send "1D"/"1W"/"1M"
# (the chart endpoint tolerates it, the scan/indicator endpoints do not).
_RESOLUTION_ALIASES = {"1D": "D", "1W": "W", "1M": "M", "D": "D", "W": "W", "M": "M"}


def normalize_resolution(resolution: str) -> str:
    """Map common resolution aliases to the upstream-documented codes."""
    return _RESOLUTION_ALIASES.get(resolution.strip().upper(), resolution)


US_EASTERN = ZoneInfo("America/New_York")


def days_ago_et(days: int) -> str:
    """The New York calendar date ``days`` before today, as YYYY-MM-DD."""
    return (datetime.now(US_EASTERN).date() - timedelta(days=days)).isoformat()


def date_to_market_open_timestamp(date_str: str) -> int:
    """Convert YYYY-MM-DD to Unix timestamp at US market open (09:30 ET).

    Uses America/New_York so EST/EDT transitions are handled automatically.
    """
    try:
        dt = datetime.strptime(f"{date_str} 09:30:00", "%Y-%m-%d %H:%M:%S").replace(tzinfo=US_EASTERN)
        return int(dt.timestamp())
    except ValueError as e:
        raise ValueError(f"Invalid date format '{date_str}'. Expected YYYY-MM-DD.") from e


def date_to_market_close_timestamp(date_str: str) -> int:
    """Convert YYYY-MM-DD to Unix timestamp at US market close (16:00 ET).

    Uses America/New_York so EST/EDT transitions are handled automatically.
    """
    try:
        dt = datetime.strptime(f"{date_str} 16:00:00", "%Y-%m-%d %H:%M:%S").replace(tzinfo=US_EASTERN)
        return int(dt.timestamp())
    except ValueError as e:
        raise ValueError(f"Invalid date format '{date_str}'. Expected YYYY-MM-DD.") from e


def date_to_start_of_day_timestamp(date_str: str) -> int:
    """Convert YYYY-MM-DD to Unix timestamp at 00:00 ET."""
    try:
        dt = datetime.strptime(date_str, "%Y-%m-%d").replace(tzinfo=US_EASTERN)
        return int(dt.timestamp())
    except ValueError as e:
        raise ValueError(f"Invalid date format '{date_str}'. Expected YYYY-MM-DD.") from e


def date_to_end_of_day_timestamp(date_str: str) -> int:
    """Convert YYYY-MM-DD to Unix timestamp at 23:59:59 ET."""
    try:
        dt = datetime.strptime(f"{date_str} 23:59:59", "%Y-%m-%d %H:%M:%S").replace(tzinfo=US_EASTERN)
        return int(dt.timestamp())
    except ValueError as e:
        raise ValueError(f"Invalid date format '{date_str}'. Expected YYYY-MM-DD.") from e


def trim_series_to_window(data: Any, from_ts: int, to_ts: int) -> Any:
    """Trim a bar/indicator series response to [from_ts, to_ts].

    Upstream widens requested windows (countback / warm-up padding), so
    responses can contain points earlier than the caller's `from`. Finds the
    inner dict carrying a "t" timestamp list (top-level or under "data") and
    slices every parallel list of the same length down to the requested window.
    Anything without that shape is returned unchanged.
    """
    if not isinstance(data, dict):
        return data

    inner = data
    if not isinstance(inner.get("t"), list):
        inner = data.get("data")
        if not isinstance(inner, dict) or not isinstance(inner.get("t"), list):
            return data

    timestamps = inner["t"]
    keep = [i for i, ts in enumerate(timestamps)
            if isinstance(ts, (int, float)) and from_ts <= ts <= to_ts]
    if len(keep) == len(timestamps):
        return data

    series_len = len(timestamps)
    for key, value in inner.items():
        if isinstance(value, list) and len(value) == series_len:
            inner[key] = [value[i] for i in keep]
    return data

