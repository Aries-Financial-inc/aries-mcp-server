"""Market Tools for Finance.dev API.

This module contains market-related tools including market status, holidays,
symbol search, equity details, and analytics.
"""

import re
from typing import Any, Dict, List, Optional

# search_web disabled: get_config was only used by that tool.
# from internal.config import get_config
from internal.infra.observability import get_logger
from internal.transport.mcp.output_formats import format_output
from internal.transport.mcp.formatters.market import (
    format_equity_details,
    format_search_symbols,
    format_market_breadth,
    format_net_inflow,
    format_market_holidays,
    format_market_status,
    # search_web disabled: formatter no longer imported.
    # format_web_search_results,
    format_analyst_ratings,
)
from .filters import apply_filters
from .filter_utils import extract_list, replace_list
# search_web disabled: TAVILY_AVAILABLE no longer imported.
# from .tools_common import api_request, TAVILY_AVAILABLE
from .pagination import fetch_all_pages
from .tools_common import api_request
from .tool_description_registry import tool_options
from .tools_error_handler import safe_tool
from .server import mcp

# Conditional import for Tavily
# search_web disabled: Tavily client no longer imported.
# if TAVILY_AVAILABLE:
#     from tavily import TavilyClient

logger = get_logger(__name__)


# Aries is a US-market product, so both market endpoints are pinned to the "US"
# venue code (which upstream treats as covering every US exchange). The tools
# deliberately expose no `exchange` argument: there is no other market to ask
# about, and letting a caller pick one only invites the HTTP 400 the upstream
# enum returns for anything it doesn't recognise.
_MARKET_EXCHANGE = "US"

# /v1/market/holiday answers ``{"holidays": [{"atDate": ..., "eventName": ...,
# "tradingHour": ...}]}``. Neither the wrapper key nor the date field is in the
# fleet-wide defaults, so without these the rows were never unwrapped and the
# date filter silently no-op'd against the whole table (F-057).
_HOLIDAY_LIST_KEYS = ("holidays",)
_HOLIDAY_DATE_FIELDS = ("atDate", "date", "holidayDate")


@mcp.tool(**tool_options("get_market_status"))
@safe_tool
async def get_market_status(output_type: int = 0) -> Dict[str, Any]:
    """
    Args:
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    response = await api_request("GET", "/v1/market/status", params={"exchange": _MARKET_EXCHANGE})
    response.raise_for_status()
    data = response.json()
    return format_output(format_market_status(data), output_type)


@mcp.tool(**tool_options("get_market_holidays"))
@safe_tool
async def get_market_holidays(
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    output_type: int = 0,
) -> Dict[str, Any]:
    """
    Args:
        date_from: Lower bound on holiday date (YYYY-MM-DD).
        date_to: Upper bound on holiday date (YYYY-MM-DD).
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """

    response = await api_request("GET", "/v1/market/holiday", params={"exchange": _MARKET_EXCHANGE})
    response.raise_for_status()
    data = response.json()
    items = extract_list(data, keys=_HOLIDAY_LIST_KEYS)
    items = apply_filters(items, date_from=date_from, date_to=date_to, fields_override={"date": _HOLIDAY_DATE_FIELDS})
    data = replace_list(data, items, keys=_HOLIDAY_LIST_KEYS)
    return format_output(format_market_holidays(data), output_type)


@mcp.tool(**tool_options("search_symbols"))
@safe_tool
async def search_symbols(
    query: str,
    limit: Optional[int] = 5,
    category: Optional[str] = None,
    sector: Optional[str] = None,
    output_type: int = 0,
) -> Dict[str, Any]:
    """
    Args:
        query: Search query. Use '.' prefix for options search (e.g., '.AAPL')
        limit: Maximum number of results to return (default: 5)
        category: CSV of asset categories (e.g. "stock,etf,option").
        sector: Sector filter (case-insensitive).
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    # Upstream ranking buries obviously-relevant results (QA: "silver" returned
    # SPACs and unrelated CBOE indices but not SLV, whose name is "iShares
    # Silver Trust"). Fetch a bigger candidate page, re-rank locally by query
    # relevance, and truncate to the caller's limit last.
    user_limit = 5 if limit is None else limit
    if user_limit < 1:
        raise ValueError(f"limit must be a positive integer, got {limit}")
    params = {"query": query, "limit": max(user_limit * 10, 50)}
    response = await api_request("GET", "/v1/marketdata/search", params=params if params else None)
    response.raise_for_status()
    data = response.json()
    items = extract_list(data)
    items = apply_filters(items, category=category, sector=sector, fields_override={"category": ("type", "category", "assetType")})
    items = _rank_search_results(items, query)[:user_limit]
    data = replace_list(data, items)
    return format_output(format_search_symbols(data), output_type)


def _rank_search_results(items: List[Any], query: str) -> List[Any]:
    """Order search results by relevance to the query.

    Sort is stable, so ties keep the upstream order. Whole-word name matches
    beat substring matches (SLV "iShares Silver Trust" over "SilverBox Corp"),
    exact/prefix symbol matches rank first, and index products are demoted for
    generic queries (they only leak in via upstream fuzzy matching).
    """
    q = query.strip().lower()

    def score(item: Any) -> int:
        if not isinstance(item, dict):
            return 0
        symbol = str(item.get("symbol", "")).lower()
        description = str(item.get("description", "")).lower()
        item_type = str(item.get("type", "")).lower()
        s = 0
        if symbol == q:
            s += 100
        elif symbol.startswith(q):
            s += 50
        if q in re.findall(r"[a-z0-9]+", description):
            s += 40
        elif q in description:
            s += 20
        if item_type == "index":
            s -= 30
        return s

    return sorted(items, key=score, reverse=True)


# search_web tool disabled — commented out so it is no longer registered with the
# MCP server and no longer appears in the tool list clients see. Restoring it means
# uncommenting this block plus the Tavily import, the formatter, the config, and
# the registry entry (see the matching "search_web disabled" comments).
#
# @mcp.tool(**tool_options("search_web"))
# @safe_tool
# async def search_web(query: str, max_results: Optional[int] = 5, output_type: int = 0) -> Dict[str, Any]:
#     """
#     Args:
#         query: Search query string
#         max_results: Maximum number of results to return (default: 5)
#         output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
#     """
#     if not TAVILY_AVAILABLE:
#         raise ImportError("tavily-python package is not installed. Please install it to use web search.")
#
#     config = get_config()
#     api_key = config.tavily.api_key
#
#     if not api_key:
#         raise ValueError("TAVILY_API_KEY is not configured. Please set it in your .env file.")
#
#     try:
#         client = TavilyClient(api_key=api_key)
#         response = client.search(query=query, max_results=max_results)
#
#         # Format results for table display
#         results = []
#         for result in response.get("results", []):
#             results.append({
#                 "title": result.get("title", ""),
#                 "url": result.get("url", ""),
#                 "content": result.get("content", ""),
#                 "score": result.get("score", 0.0),
#             })
#
#         return format_output(format_web_search_results(results), output_type)
#     except Exception as e:
#         logger.error("Error in search_web", error=str(e))
#         raise


@mcp.tool(**tool_options("get_equity_details"))
@safe_tool
async def get_equity_details(symbols: str, output_type: int = 0) -> Dict[str, Any]:
    """
    Args:
        symbols: Comma-separated list of equity symbols (e.g., AAPL,MSFT,GOOGL)
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    response = await api_request("GET", "/v1/marketdata/equities/details", params={"symbols": symbols})
    response.raise_for_status()
    data = response.json()
    return format_output(format_equity_details(data), output_type)


@mcp.tool(**tool_options("get_analyst_ratings"))
@safe_tool
async def get_analyst_ratings(
    tickers: Optional[str] = None,
    page: Optional[int] = 1,
    pageSize: Optional[int] = 20,
    date: Optional[str] = None,
    dateFrom: Optional[str] = None,
    dateTo: Optional[str] = None,
    importance: Optional[int] = None,
    status: Optional[str] = None,
    output_type: int = 0
) -> Dict[str, Any]:
    """
    Args:
        tickers: Comma-separated list of ticker symbols (max 50, e.g., "AAPL,GOOGL") - optional
        page: Page number for pagination (default: 1, min: 1) - optional
        pageSize: Number of results per page (default: 20, max: 1000, min: 1) - optional
        date: Specific date in YYYY-MM-DD format - optional
        dateFrom: Start date in YYYY-MM-DD format - optional
        dateTo: End date in YYYY-MM-DD format - optional
        importance: Minimum importance level (0-5) - optional
        status: CSV of rating actions (e.g. UPGRADE, DOWNGRADE, INITIATE, MAINTAIN).
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    params = {}
    if tickers:
        params["tickers"] = tickers
    if page:
        params["page"] = page
    if pageSize:
        params["pageSize"] = pageSize
    if date:
        params["date"] = date
    if dateFrom:
        params["dateFrom"] = dateFrom
    if dateTo:
        params["dateTo"] = dateTo
    if importance is not None:
        params["importance"] = importance
    fetched = await fetch_all_pages(
        path="/v1/analytics/ratings", base_params=params,
        list_keys=("ratings",),
    )
    items = fetched.rows
    wanted = [s.strip().upper() for s in (status or "").split(",") if s.strip()]
    if wanted:
        # action_company carries "Upgrades" / "Initiates Coverage On"; match
        # the documented stem (UPGRADE, INITIATE, ...) as a prefix.
        items = [
            r for r in items
            if any(str(r.get("action_company") or "").upper().startswith(w) for w in wanted)
        ]
    data = replace_list(fetched.raw_first_page, items, keys=("ratings",))
    return format_output(format_analyst_ratings(data), output_type)


@mcp.tool(**tool_options("get_market_breadth"))
@safe_tool
async def get_market_breadth(output_type: int = 0) -> Dict[str, Any]:
    """
    Args:
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    response = await api_request("GET", "/v1/analytics/market-breadth")
    response.raise_for_status()
    data = response.json()
    return format_output(format_market_breadth(data), output_type)


@mcp.tool(**tool_options("get_net_inflow"))
@safe_tool
async def get_net_inflow(
    sector: Optional[str] = None,
    output_type: int = 0,
) -> Dict[str, Any]:
    """
    Args:
        sector: Sector filter (case-insensitive equality).
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    response = await api_request("GET", "/v1/analytics/net-inflow")
    response.raise_for_status()
    data = response.json()
    items = extract_list(data)
    items = apply_filters(items, sector=sector)
    data = replace_list(data, items)
    return format_output(format_net_inflow(data), output_type)
