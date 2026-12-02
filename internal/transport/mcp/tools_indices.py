"""Indices Tools for Finance.dev API.

This module contains indices-related tools including indices groups, list,
search, realtime values, and historical bars.
"""

import math
from datetime import datetime
from typing import Any, Dict, List, Optional

from internal.infra.observability import get_logger
from internal.infra.mongo.client import get_mongo_pool
from internal.infra.mongo import pagination_cache
from internal.transport.mcp.formatters.indices import (
    INDEX_BARS_MAX,
    format_indices_bars,
    format_indices_chart_bars,
    format_indices_groups,
    format_indices_list,
    format_indices_realtime_values,
    index_bars_over_cap_message,
)
from internal.transport.mcp.output_formats import format_output
from .tools_common import api_request, get_credentials_from_context
from .tool_description_registry import tool_options
from .tools_error_handler import safe_tool
from .server import mcp

logger = get_logger(__name__)

# The documented maximum page of the list endpoints.
MAX_LIST_PAGE_SIZE = 100
# The documented form for get_indices_bars and get_indices_chart_bars (plan 41/27 C27-01).
_INDEX_DT_FORMAT = "%m/%d/%Y %I:%M %p"


@mcp.tool(**tool_options("get_indices_groups"))
@safe_tool
async def get_indices_groups(output_type: int = 0) -> Dict[str, Any]:
    """
    Args:
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    response = await api_request("GET", "/v1/indices/groups")
    response.raise_for_status()
    data = response.json()
    return format_output(format_indices_groups(data), output_type)


@mcp.tool(**tool_options("get_indices_list"))
@safe_tool
async def get_indices_list(
    index_group: str,
    page_size: int,
    next_page: Optional[str] = None,
    output_type: int = 0
) -> Dict[str, Any]:
    """
    Args:
        index_group: Index group identifier (e.g., IND_CBOM) (optional)
        page_size: Number of results per page (e.g., 100) (optional)
        next_page: Pagination token from previous response to get next page of results (optional)
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    page_size = min(max(page_size, 1), MAX_LIST_PAGE_SIZE)
    params = {}
    
    params["indexGroup"] = index_group
    params["pageSize"] = page_size
    if next_page:
        params["nextPage"] = next_page

    response = await api_request("GET", "/v1/indices/list", params=params)
    
    response.raise_for_status()
    data = response.json()
    return format_output(
        format_indices_list(data, page_size=page_size, token_param="next_page"), output_type,
    )


@mcp.tool(**tool_options("get_indices_by_group"))
@safe_tool
async def get_indices_by_group(
    index_group: str,
    next_page: Optional[str] = None,
    output_type: int = 0,
) -> Dict[str, Any]:
    """
    Args:
        index_group: Index group identifier (e.g., IND_CBOM)
        next_page: Pagination token from a previous response (optional)
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    params = {
        "indexGroup": index_group
    }
    if next_page:
        params["nextPage"] = next_page
    response = await api_request("GET", "/v1/indices/by-group", params=params)
    response.raise_for_status()
    data = response.json()
    return format_output(format_indices_list(data, token_param="next_page"), output_type)


@mcp.tool(**tool_options("search_indices"))
@safe_tool
async def search_indices(
    index_name: str,
    filter_symbol: Optional[str] = None,
    filter_name: Optional[str] = None,
    page: int = 1,
    page_size: int = 50,
    output_type: int = 0,
) -> Dict[str, Any]:
    """
    Args:
        index_name: Index name to search for (e.g., S&P 500). Special characters like & will be automatically URL encoded.
        filter_symbol: Optional filter to narrow results by symbol (case-insensitive substring match, e.g., 'SPX')
        filter_name: Optional filter to narrow results by index name (case-insensitive substring match, e.g., 'Total Return')
        page: Page number to return (default 1)
        page_size: Number of results per page (1-100, default 50)
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    page = max(1, page)
    page_size = max(1, min(page_size, 100))

    # Build a session-scoped cache key
    _, _, mcp_session_id, user_session_id = await get_credentials_from_context()
    session_id = mcp_session_id or user_session_id or "anonymous"
    cache_key = pagination_cache.make_cache_key(
        session_id, "search_indices", index_name.strip().lower()
    )

    pool = get_mongo_pool()
    has_filters = bool(filter_symbol or filter_name)

    # 1. Try cache (with page clamping) — use directly when no filters are active
    if pool is not None and not has_filters:
        cached = await pagination_cache.get_page_clamped(
            pool, cache_key, page, page_size
        )
        if cached is not None:
            return format_output(
                format_indices_list(
                    cached["data"],
                    page=cached["page"],
                    page_size=page_size,
                    total=cached["total"],
                    paged=True,
                    identifier_column=True,
                ),
                output_type,
            )

    # 2. Need full dataset — either cache miss or filters are active
    all_indices: Optional[List[Dict[str, Any]]] = None

    # Try to get full dataset from cache (for filtering)
    if pool is not None and has_filters:
        cached = await pagination_cache.get_page(
            pool, cache_key, 1, 999_999
        )
        if cached is not None:
            all_indices = cached["data"]

    # 3. Cache miss — fetch from API
    if all_indices is None:
        params = {"indexName": index_name}
        response = await api_request("GET", "/v1/indices/search", params=params)
        response.raise_for_status()
        data = response.json()

        # Normalize to flat list
        if isinstance(data, list):
            all_indices = data
        elif isinstance(data, dict):
            all_indices = data.get("indices", data.get("data", []))
        else:
            all_indices = []

        # Store full dataset in cache
        if pool is not None and all_indices:
            await pagination_cache.put(pool, cache_key, all_indices)

    # 4. Apply filters
    filtered = all_indices
    if filter_symbol:
        fs = filter_symbol.strip().lower()
        filtered = [
            item for item in filtered
            if isinstance(item, dict) and fs in item.get("symbol", "").lower()
        ]
    if filter_name:
        fn = filter_name.strip().lower()
        filtered = [
            item for item in filtered
            if isinstance(item, dict) and fn in item.get("indexName", "").lower()
        ]

    # 5. Clamp page to valid range, then slice
    page_data, page, total = pagination_cache.clamp_page_slice(
        filtered, page, page_size
    )

    return format_output(
        format_indices_list(
            page_data,
            page=page,
            page_size=page_size,
            total=total,
            paged=True,
            identifier_column=True,
        ),
        output_type,
    )


# Major indices whose SYMBOL.INDEX_GROUP pair is fixed, so a bare name needs no search (plan 41/27
# C27-05). Only SPX is pinned: it is the pair in the recorded search answers. The other majors
# wait for the I1 probe. Do not guess a pair.
PINNED_INDEX_IDENTIFIERS = {
    "SPX": "SPX.IND_CBOM",  # confirm with I1
}


async def _resolve_bare_index_symbol(symbol: str) -> Optional[str]:
    """Resolve a bare index symbol (e.g. ``SPX``) to ``SYMBOL.INDEX_GROUP`` (e.g. ``SPX.IND_CBOM``).

    The realtime endpoint requires the composite ``SYMBOL.INDEX_GROUP`` form; a bare symbol
    returns empty data. We look the symbol up via the search endpoint and use the exact
    (case-insensitive) symbol match. Returns ``None`` when it can't be resolved so the caller
    keeps the original token unchanged (no regression vs. the previous behavior).
    """
    target = symbol.strip().upper()
    if target in PINNED_INDEX_IDENTIFIERS:
        return PINNED_INDEX_IDENTIFIERS[target]
    try:
        resp = await api_request("GET", "/v1/indices/search", params={"indexName": symbol})
        resp.raise_for_status()
        indices = resp.json().get("indices", [])
    except Exception:
        logger.warning("[INDICES] symbol resolution failed for %r", symbol, exc_info=True)
        return None

    for item in indices:
        if item.get("symbol", "").upper() == target and item.get("indexGroup"):
            return f"{item['symbol']}.{item['indexGroup']}"
    return None


def _check_index_datetime(name: str, value: str) -> str:
    """Return the trimmed value when it is in the documented form; otherwise a ValueError."""
    try:
        datetime.strptime(value.strip(), _INDEX_DT_FORMAT)
    except ValueError:
        raise ValueError(
            f"{name} must be MM/DD/YYYY HH:MM am/pm, for example 02/13/2026 9:30 am; "
            f"got {str(value)[:40]!r}"
        ) from None
    return value.strip()


async def _normalize_index_identifiers(identifiers: str) -> str:
    """Ensure each identifier is in ``SYMBOL.INDEX_GROUP`` form, resolving bare symbols.

    Tokens already containing ``.`` (the group suffix) are left untouched. Bare symbols are
    resolved via :func:`_resolve_bare_index_symbol`; if resolution fails the original token is
    kept so the result degrades to the previous behavior rather than dropping the identifier.
    """
    tokens = [tok.strip() for tok in identifiers.split(",") if tok.strip()]
    if not tokens:
        return identifiers
    resolved = [tok if "." in tok else (await _resolve_bare_index_symbol(tok) or tok) for tok in tokens]
    return ",".join(resolved)


def _check_index_datetime(name: str, value: str) -> str:
    """Return the trimmed value when it is in the documented form; otherwise a ValueError."""
    try:
        datetime.strptime(value.strip(), _INDEX_DT_FORMAT)
    except ValueError:
        raise ValueError(
            f"{name} must be MM/DD/YYYY HH:MM am/pm, for example 02/13/2026 9:30 am; "
            f"got {str(value)[:40]!r}"
        ) from None
    return value.strip()


@mcp.tool(**tool_options("get_indices_realtime_values"))
@safe_tool
async def get_indices_realtime_values(identifiers: str, identifier_type: Optional[str] = None, output_type: int = 0) -> Dict[str, Any]:
    """
    Args:
        identifiers: Comma-separated list of index identifiers (e.g., SPX.IND_CBOM,SPXWCHF.IND_SPF)
        identifier_type: Type of identifier (e.g., Symbol, INSI, Valoren)
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    # Bare symbols (no ".INDEX_GROUP" suffix) return empty from the realtime endpoint; resolve
    # them to the composite form. Only meaningful for Symbol identifiers — ISIN/Valoren are global.
    if identifier_type is None or identifier_type.strip().lower() == "symbol":
        identifiers = await _normalize_index_identifiers(identifiers)
    params = {
        "identifiers": identifiers,
    }
    if identifier_type is not None:
        params["identifierType"] = identifier_type
    response = await api_request("GET", "/v1/indices/realtime/values", params=params)
    response.raise_for_status()
    data = response.json()
    requested = [t.split(".")[0] for t in identifiers.split(",") if t.strip()]
    return format_output(
        format_indices_realtime_values(data, requested_symbols=requested), output_type,
    )


@mcp.tool(**tool_options("get_indices_bars"))
@safe_tool
async def get_indices_bars(
    identifier: str,
    start_time: str,
    end_time: str,
    precision: str,
    period: int,
    output_type: int = 0
) -> Dict[str, Any]:
    """
    Args:
        identifier: Index identifier (e.g., SPX.IND_CBOM)
        start_time: Start time in MM/DD/YYYY HH:MM am/pm format (e.g., 02/13/2026 9:30 am)
        end_time: End time in MM/DD/YYYY HH:MM am/pm format (e.g., 02/13/2026 9:45 am)
        precision: Time precision (e.g., Minutes, Hours, Days)
        period: Period value (e.g., 1)
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    identifier = await _normalize_index_identifiers(identifier)
    start_time = _check_index_datetime("start_time", start_time)
    end_time = _check_index_datetime("end_time", end_time)
    if precision.strip().lower() in ("minute", "minutes"):
        # Conservative pre-check (C27-03); the exact count after the call decides borderline cases.
        span_days = (
            datetime.strptime(end_time, _INDEX_DT_FORMAT) - datetime.strptime(start_time, _INDEX_DT_FORMAT)
        ).days
        estimate = math.ceil(span_days * 5 / 7) * math.ceil(390 / max(1, period))
        if estimate > 2 * INDEX_BARS_MAX:
            raise ValueError(index_bars_over_cap_message(estimate, span_days, precision))
    params = {
        "identifier": identifier,
        "startTime": start_time,
        "endTime": end_time,
        "precision": precision,
        "period": period
    }
    response = await api_request("GET", "/v1/indices/bars", params=params)
    response.raise_for_status()
    data = response.json()
    if len(data.get("bars") or []) > INDEX_BARS_MAX:
        raise ValueError(index_bars_over_cap_message(len(data["bars"])))
    return format_output(format_indices_bars(data), output_type)


@mcp.tool(**tool_options("get_indices_chart_bars"))
@safe_tool
async def get_indices_chart_bars(
    identifier: str,
    start_time: str,
    end_time: str,
    precision: str,
    period: int,
    identifier_type: str,
    include_extended: Optional[bool] = None,
    output_type: int = 0
) -> Dict[str, Any]:
    """
    Args:
        identifier: Index identifier (e.g., SPX.IND_CBOM)
        start_time: Start time in MM/DD/YYYY HH:MM am/pm format (e.g., 12/31/2025 9:00 am)
        end_time: End time in MM/DD/YYYY HH:MM am/pm format (e.g., 1/7/2026 9:30 am)
        precision: Time precision (e.g., Minute, Hour, Day)
        period: Period value (e.g., 15 for 15-minute bars)
        identifier_type: Type of identifier (e.g., Symbol)
        include_extended: Whether to include extended hours data (optional, default: false)
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    if identifier_type.strip().lower() == "symbol":
        identifier = await _normalize_index_identifiers(identifier)
    start_time = _check_index_datetime("start_time", start_time)
    end_time = _check_index_datetime("end_time", end_time)
    params = {
        "identifier": identifier,
        "startTime": start_time,
        "endTime": end_time,
        "precision": precision,
        "period": period,
        "identifierType": identifier_type
    }
    if include_extended is not None:
        params["includeExtended"] = include_extended
    
    response = await api_request("GET", "/v1/indices/chart-bars", params=params)
    response.raise_for_status()
    data = response.json()
    return format_output(format_indices_chart_bars(data), output_type)
