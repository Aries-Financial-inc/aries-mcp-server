"""Stock Estimates Tools for Finance.dev API.

This module contains stock estimate-related tools including price targets,
upgrade/downgrade history, revenue estimates, EPS estimates, and more.
"""

from typing import Any, Dict, Optional

from internal.infra.observability import get_logger
from internal.transport.mcp.output_formats import format_output
from internal.transport.mcp.formatters.estimates import (
    format_analyst_insights,
    format_earnings_surprises,
    format_ebit_estimate,
    format_ebitda_estimate,
    format_eps_estimate,
    format_price_target,
    format_revenue_estimate,
    format_stock_splits,
    format_upgrade_downgrade,
)
from .filters import apply_filters
from .filter_utils import extract_list, replace_list
from .pagination import fetch_all_pages
from .tools_common import api_request
from .server import mcp
from .tool_description_registry import tool_options
from .tools_error_handler import safe_tool

logger = get_logger(__name__)

_UPGRADE_DOWNGRADE_ACTIONS = {
    "UPGRADE": "up",
    "DOWNGRADE": "down",
    "INITIATE": "init",
    "MAINTAIN": "main",
    "REITERATE": "reit",
}


@mcp.tool(**tool_options("get_price_target"))
@safe_tool
async def get_price_target(symbol: str, output_type: int = 0) -> Dict[str, Any]:
    """
    Args:
        symbol: The trading symbol (e.g., AAPL, MSFT)
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    response = await api_request("GET", "/v1/stock/price-target", params={"symbol": symbol})
    response.raise_for_status()
    data = response.json()
    return format_output(format_price_target(data), output_type)


@mcp.tool(**tool_options("get_upgrade_downgrade"))
@safe_tool
async def get_upgrade_downgrade(
    symbol: Optional[str],
    from_date: Optional[str] = None,
    to: Optional[str] = None,
    category: Optional[str] = None,
    output_type: int = 0,
) -> Dict[str, Any]:
    """
    Args:
        symbol: The trading symbol (e.g., AAPL, MSFT)
        from_date: Start date in YYYY-MM-DD format (optional)
        to: End date in YYYY-MM-DD format (optional)
        category: CSV of rating actions (e.g. "UPGRADE,DOWNGRADE,INITIATE,MAINTAIN"); case-insensitive.
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    params = {}
    if symbol:
        params["symbol"] = symbol
    if from_date:
        params["from"] = from_date
    if to:
        params["to"] = to
    if category:
        # Upstream sends short action codes ("up", "down", ...); map the
        # documented words onto them.
        category = ",".join(
            _UPGRADE_DOWNGRADE_ACTIONS.get(c.strip().upper(), c.strip())
            for c in category.split(",")
        )
    fetched = await fetch_all_pages(
        path="/v1/stock/upgrade-downgrade", base_params=params,
        list_keys=("upgradeDowngrades",),
    )
    items = apply_filters(
        fetched.rows, category=category,
        fields_override={"category": ("action", "ratingAction", "type", "category")},
    )
    data = replace_list(fetched.raw_first_page, items, keys=("upgradeDowngrades",))
    return format_output(format_upgrade_downgrade(data), output_type)


@mcp.tool(**tool_options("get_revenue_estimate"))
@safe_tool
async def get_revenue_estimate(symbol: str, freq: Optional[str] = None, output_type: int = 0) -> Dict[str, Any]:
    """
    Args:
        symbol: The trading symbol (e.g., AAPL, MSFT)
        freq: Frequency of the estimate (e.g., annual, quarterly) (optional)
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    params = {"symbol": symbol}
    if freq:
        params["freq"] = freq
    response = await api_request("GET", "/v1/stock/revenue-estimate", params=params)
    response.raise_for_status()
    data = response.json()
    return format_output(format_revenue_estimate(data), output_type)


@mcp.tool(**tool_options("get_ebitda_estimate"))
@safe_tool
async def get_ebitda_estimate(symbol: str, freq: Optional[str] = None, output_type: int = 0) -> Dict[str, Any]:
    """
    Args:
        symbol: The trading symbol (e.g., AAPL, MSFT)
        freq: Frequency of the estimate (e.g., annual, quarterly) (optional)
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    params = {"symbol": symbol}
    if freq:
        params["freq"] = freq
    response = await api_request("GET", "/v1/stock/ebitda-estimate", params=params)
    response.raise_for_status()
    data = response.json()
    return format_output(format_ebitda_estimate(data), output_type)


@mcp.tool(**tool_options("get_ebit_estimate"))
@safe_tool
async def get_ebit_estimate(symbol: str, freq: Optional[str] = None, output_type: int = 0) -> Dict[str, Any]:
    """
    Args:
        symbol: The trading symbol (e.g., AAPL, MSFT)
        freq: Frequency of the estimate (e.g., annual, quarterly) (optional)
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    params = {"symbol": symbol}
    if freq:
        params["freq"] = freq
    response = await api_request("GET", "/v1/stock/ebit-estimate", params=params)
    response.raise_for_status()
    data = response.json()
    return format_output(format_ebit_estimate(data), output_type)


@mcp.tool(**tool_options("get_eps_estimate"))
@safe_tool
async def get_eps_estimate(symbol: str, freq: Optional[str] = None, output_type: int = 0) -> Dict[str, Any]:
    """
    Args:
        symbol: The trading symbol (e.g., AAPL, MSFT)
        freq: Frequency of the estimate (e.g., annual, quarterly) (optional)
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    params = {"symbol": symbol}
    if freq:
        params["freq"] = freq
    response = await api_request("GET", "/v1/stock/eps-estimate", params=params)
    response.raise_for_status()
    data = response.json()
    return format_output(format_eps_estimate(data), output_type)


@mcp.tool(**tool_options("get_earnings_surprises"))
@safe_tool
async def get_earnings_surprises(
    symbol: str,
    limit: Optional[int] = None,
    sort_by: Optional[str] = None,
    sort_order: Optional[str] = None,
    min_change_pct: Optional[float] = None,
    output_type: int = 0,
) -> Dict[str, Any]:
    """
    Args:
        symbol: The trading symbol (e.g., AAPL, MSFT)
        limit: Maximum number of results (optional)
        sort_by: Field name to sort by (e.g. "surprisePercent", "period").
        sort_order: 'asc' or 'desc'.
        min_change_pct: Lower bound on surprise %.
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    # Newest first by default; the upstream does not take limit, so it applies after the sort.
    sort_by = sort_by or "period"
    sort_order = sort_order or "desc"
    fetched = await fetch_all_pages(
        path="/v1/stock/earnings", base_params={"symbol": symbol},
        list_keys=("earningSurprises",),
    )
    items = apply_filters(
        fetched.rows,
        sort_by=sort_by,
        sort_order=sort_order,
        min_change_pct=min_change_pct,
        fields_override={"change_pct": ("surprisePercent", "surprisePct", "changePercent")},
    )
    if limit:
        items = items[:limit]
    data = replace_list(fetched.raw_first_page, items, keys=("earningSurprises",))
    return format_output(format_earnings_surprises(data), output_type)


@mcp.tool(**tool_options("get_stock_splits"))
@safe_tool
async def get_stock_splits(
    ticker: Optional[str] = None,
    tickers_any_of: Optional[str] = None,
    ticker_from: Optional[str] = None,
    ticker_after: Optional[str] = None,
    ticker_to: Optional[str] = None,
    ticker_before: Optional[str] = None,
    execution_date: Optional[str] = None,
    execution_date_from: Optional[str] = None,
    execution_date_after: Optional[str] = None,
    execution_date_to: Optional[str] = None,
    execution_date_before: Optional[str] = None,
    adjustment_type: Optional[str] = None,
    adjustment_types: Optional[str] = None,
    limit: Optional[int] = None,
    sort: Optional[str] = None,
    next: Optional[str] = None,
    output_type: int = 0,
) -> Dict[str, Any]:
    """
    Args:
        ticker: Single ticker symbol only (e.g., AAPL). For multiple symbols use tickers_any_of (optional)
        tickers_any_of: Comma-separated list of ticker symbols (e.g., AAPL,TSLA,NVDA) (optional)
        ticker_from: Filter tickers >= this value, inclusive (e.g., A) (optional)
        ticker_after: Filter tickers > this value, exclusive (e.g., A) (optional)
        ticker_to: Filter tickers <= this value, inclusive (e.g., Z) (optional)
        ticker_before: Filter tickers < this value, exclusive (e.g., Z) (optional)
        execution_date: Exact execution date in YYYY-MM-DD format (optional)
        execution_date_from: Splits executed on or after this date, YYYY-MM-DD (optional)
        execution_date_after: Splits executed after this date, exclusive, YYYY-MM-DD (optional)
        execution_date_to: Splits executed on or before this date, YYYY-MM-DD (optional)
        execution_date_before: Splits executed before this date, exclusive, YYYY-MM-DD (optional)
        adjustment_type: Exact type - forward_split, reverse_split, stock_dividend (optional)
        adjustment_types: Comma-separated list of adjustment types (e.g., forward_split,reverse_split) (optional)
        limit: Maximum number of results, 1-5000 (optional)
        sort: Comma-separated sort columns with .asc/.desc (default: ticker.asc) (optional)
        next: Pagination cursor from a previous response (optional)
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    params = {}
    if ticker:
        params["ticker"] = ticker
    if tickers_any_of:
        params["tickersAnyOf"] = tickers_any_of
    if ticker_from:
        params["tickerFrom"] = ticker_from
    if ticker_after:
        params["tickerAfter"] = ticker_after
    if ticker_to:
        params["tickerTo"] = ticker_to
    if ticker_before:
        params["tickerBefore"] = ticker_before
    if execution_date:
        params["executionDate"] = execution_date
    if execution_date_from:
        params["executionDateFrom"] = execution_date_from
    if execution_date_after:
        params["executionDateAfter"] = execution_date_after
    if execution_date_to:
        params["executionDateTo"] = execution_date_to
    if execution_date_before:
        params["executionDateBefore"] = execution_date_before
    if adjustment_type:
        params["adjustmentType"] = adjustment_type
    if adjustment_types:
        params["adjustmentTypes"] = adjustment_types
    if limit:
        params["limit"] = limit
    if sort:
        params["sort"] = sort
    if next:
        params["next"] = next

    response = await api_request("GET", "/v1/stock/split", params=params if params else None)
    response.raise_for_status()
    data = response.json()
    return format_output(format_stock_splits(data), output_type)


@mcp.tool(**tool_options("get_analyst_insights"))
@safe_tool
async def get_analyst_insights(symbols: str, output_type: int = 0) -> Dict[str, Any]:
    """
    Args:
        symbols: The trading symbol (e.g., AAPL, MSFT)
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    response = await api_request("GET", "/v1/analytics/insights", params={"symbols": symbols})
    response.raise_for_status()
    data = response.json()
    return format_output(format_analyst_insights(data), output_type)
