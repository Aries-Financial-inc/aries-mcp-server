"""Equity Tools for Finance.dev API.

This module contains equity-related tools including top gainers, losers, 
most active stocks, sector analysis, and options gainers.
"""

from typing import Any, Callable, Dict, Optional

from internal.domain.sector_taxonomy import EQUITY_SECTORS, canonical_equity_sector
from internal.infra.observability import get_logger
from internal.transport.mcp.formatters.equity import (
    format_top_gainers,
    format_top_losers,
    format_most_active,
    format_sector_wise_change,
    format_top_options_gainers,
    format_top_volume_options,
    format_sector_tickers,
)
from .filters import apply_filters
from .filter_utils.equity import extract_list, replace_list
from .movers_rules import MOVERS_WINDOW, apply_movers_rules, movers_notices
from .pagination import fetch_all_pages
from .tools_common import api_request
from .server import mcp
from .tool_description_registry import tool_options
from .tools_error_handler import safe_tool
from internal.transport.mcp.output_formats import format_output

logger = get_logger(__name__)


def _movers_result(
    fetched: Any,
    formatter: Callable[..., Dict[str, Any]],
    default_title: str,
    *,
    table_title: Optional[str],
    limit: int,
    min_price: Optional[float],
    min_volume: Optional[int],
    sector: Optional[str],
    symbol_contains: Optional[str],
    include_artifacts: bool,
    output_type: int,
) -> Dict[str, Any]:
    """Default rules, then the caller's filters, then the limit, over one fetched 99-row window."""
    kept, excluded = apply_movers_rules(fetched.rows, include_artifacts=include_artifacts)
    matched = apply_filters(
        kept, min_price=min_price, min_volume=min_volume,
        sector=sector, symbol_contains=symbol_contains,
    )
    shown = matched[:limit]
    base = table_title or default_title
    result = formatter(replace_list(fetched.raw_first_page, shown), table_title=base)
    result["table"]["title"] = (
        f"{base} — {len(shown)} shown, {len(matched)} matched, "
        f"{len(fetched.rows)} scanned, {sum(excluded.values())} excluded"
    )
    notices = movers_notices(excluded, shown)
    if notices:
        result["notice"] = " ".join(notices)
    return format_output(result, output_type)


@mcp.tool(**tool_options("get_top_gainers"))
@safe_tool
async def get_top_gainers(
    limit: int = 10,
    min_price: Optional[float] = None,
    min_volume: Optional[int] = None,
    sector: Optional[str] = None,
    symbol_contains: Optional[str] = None,
    include_artifacts: bool = False,
    table_title: Optional[str] = None,
    output_type: int = 0,
) -> Dict[str, Any]:
    """
    Args:
        limit: Number of results to return (1-99, default: 10)
        min_price: Lower bound on price (USD).
        min_volume: Lower bound on volume.
        sector: Sector filter.
        symbol_contains: Case-insensitive substring on symbol.
        include_artifacts: Keep warrants, rights, units and prints under 10,000 shares. Default false.
        table_title: Custom title for the results table (optional)
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    fetched = await fetch_all_pages(path="/v1/equity/top-gainers", base_params={"limit": MOVERS_WINDOW}, max_pages=1)
    return _movers_result(
        fetched, format_top_gainers, "Top Gainers",
        table_title=table_title, limit=limit, min_price=min_price,
        min_volume=min_volume, sector=sector, symbol_contains=symbol_contains,
        include_artifacts=include_artifacts, output_type=output_type,
    )


@mcp.tool(**tool_options("get_top_losers"))
@safe_tool
async def get_top_losers(
    limit: int = 10,
    min_price: Optional[float] = None,
    min_volume: Optional[int] = None,
    sector: Optional[str] = None,
    symbol_contains: Optional[str] = None,
    include_artifacts: bool = False,
    table_title: Optional[str] = None,
    output_type: int = 0,
) -> Dict[str, Any]:
    """
    Args:
        limit: Number of results to return (1-99, default: 10)
        min_price: Lower bound on price (USD).
        min_volume: Lower bound on volume.
        sector: Sector filter.
        symbol_contains: Case-insensitive substring on symbol.
        include_artifacts: Keep warrants, rights, units and prints under 10,000 shares. Default false.
        table_title: Custom title for the results table (optional)
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    fetched = await fetch_all_pages(path="/v1/equity/top-losers", base_params={"limit": MOVERS_WINDOW}, max_pages=1)
    return _movers_result(
        fetched, format_top_losers, "Top Losers",
        table_title=table_title, limit=limit, min_price=min_price,
        min_volume=min_volume, sector=sector, symbol_contains=symbol_contains,
        include_artifacts=include_artifacts, output_type=output_type,
    )


@mcp.tool(**tool_options("get_most_active"))
@safe_tool
async def get_most_active(
    limit: int = 10,
    min_price: Optional[float] = None,
    min_volume: Optional[int] = None,
    sector: Optional[str] = None,
    symbol_contains: Optional[str] = None,
    include_artifacts: bool = False,
    table_title: Optional[str] = None,
    output_type: int = 0,
) -> Dict[str, Any]:
    """
    Args:
        limit: Number of results to return (1-99, default: 10)
        min_price: Lower bound on price (USD).
        min_volume: Lower bound on volume.
        sector: Sector filter.
        symbol_contains: Case-insensitive substring on symbol.
        include_artifacts: Keep warrants, rights, units and prints under 10,000 shares. Default false.
        table_title: Custom title for the results table (optional)
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    fetched = await fetch_all_pages(path="/v1/equity/top-most-active", base_params={"limit": MOVERS_WINDOW}, max_pages=1)
    return _movers_result(
        fetched, format_most_active, "Most Active Stocks",
        table_title=table_title, limit=limit, min_price=min_price,
        min_volume=min_volume, sector=sector, symbol_contains=symbol_contains,
        include_artifacts=include_artifacts, output_type=output_type,
    )


@mcp.tool(**tool_options("get_sector_wise_change"))
@safe_tool
async def get_sector_wise_change(limit: Optional[int] = None, output_type: int = 0) -> Dict[str, Any]:
    """
    Args:
        limit: Maximum number of results (optional)
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    params = {}
    if limit is not None:
        params["limit"] = limit

    response = await api_request("GET", "/v1/equity/sector-wise-change", params=params if params else None)
    response.raise_for_status()
    data = response.json()
    return format_output(format_sector_wise_change(data), output_type)


@mcp.tool(**tool_options("get_top_options_gainers_stocks"))
@safe_tool
async def get_top_options_gainers_stocks(
    size: int = 10,
    min_volume: Optional[int] = None,
    sector: Optional[str] = None,
    output_type: int = 0,
) -> Dict[str, Any]:
    """
    Args:
        size: Number of results to return (1-99, default: 10)
        min_volume: Lower bound on options volume.
        sector: Sector filter (case-insensitive).
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    response = await api_request("GET", "/v1/options/stocks/top-gainers", params={"size": size})
    response.raise_for_status()
    data = response.json()
    items = extract_list(data)
    items = apply_filters(items, min_volume=min_volume, sector=sector)
    data = replace_list(data, items)
    return format_output(format_top_options_gainers(data), output_type)


@mcp.tool(**tool_options("get_top_volume_options_stocks"))
@safe_tool
async def get_top_volume_options_stocks(
    size: int = 10,
    min_volume: Optional[int] = None,
    sector: Optional[str] = None,
    output_type: int = 0,
) -> Dict[str, Any]:
    """
    Args:
        size: Number of results to return (1-99, default: 10)
        min_volume: Lower bound on options volume.
        sector: Sector filter (case-insensitive).
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    response = await api_request("GET", "/v1/options/stocks/top-volume", params={"size": size})
    response.raise_for_status()
    data = response.json()
    items = extract_list(data)
    items = apply_filters(items, min_volume=min_volume, sector=sector)
    data = replace_list(data, items)
    return format_output(format_top_volume_options(data, f"Top Volume Options Stocks ({size})"), output_type)


@mcp.tool(**tool_options("get_top_volume_options_etfs"))
@safe_tool
async def get_top_volume_options_etfs(
    size: int = 10,
    min_volume: Optional[int] = None,
    sector: Optional[str] = None,
    output_type: int = 0,
) -> Dict[str, Any]:
    """
    Args:
        size: Number of results to return (1-99, default: 10)
        min_volume: Lower bound on options volume.
        sector: Sector filter (case-insensitive).
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    response = await api_request("GET", "/v1/options/etfs/top-volume", params={"size": size})
    response.raise_for_status()
    data = response.json()
    items = extract_list(data)
    items = apply_filters(items, min_volume=min_volume, sector=sector)
    data = replace_list(data, items)
    return format_output(format_top_volume_options(data, f"Top Volume Options ETFs ({size})"), output_type)


@mcp.tool(**tool_options("get_sector_tickers"))
@safe_tool
async def get_sector_tickers(
    sector: str,
    min_market_cap: Optional[float] = None,
    sort_by: Optional[str] = None,
    sort_order: Optional[str] = None,
    output_type: int = 0,
) -> Dict[str, Any]:
    """
    Args:
        sector: The sector to filter by -> Available sectors options: [ "ENERGY&TRANSPORTATION", "FINANCE", "INDUSTRIALAPPLICATIONSANDSERVICES", "LIFESCIENCES", "MANUFACTURING", "REALESTATE&CONSTRUCTION", "TECHNOLOGY", "TRADE&SERVICES"]
        min_market_cap: Lower bound on market capitalization (USD).
        sort_by: Field name to sort by (e.g. "marketCap").
        sort_order: 'asc' or 'desc'.
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    key = canonical_equity_sector(sector)
    if key is None:
        return {
            "error": "ValidationError",
            "message": f"sector '{sector}' is not an equity sector. "
                       f"Must be one of: {', '.join(EQUITY_SECTORS)}.",
        }
    # Upstream matches the uppercase enum case-sensitively: "Technology" -> 0 rows.
    params = {"sector": key}
    fetched = await fetch_all_pages(path="/v1/equity/sector-tickers", base_params=params)
    items = apply_filters(fetched.rows, min_market_cap=min_market_cap, sort_by=sort_by, sort_order=sort_order)
    data = replace_list(fetched.raw_first_page, items)
    return format_output(format_sector_tickers(data, key), output_type)
