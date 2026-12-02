"""Stocks Tools for Finance.dev API.

This module contains stock-related tools including aggregates, open/close,
previous day, unified snapshot, and last quote.
"""

from typing import Any, Dict, List, Literal, Optional

from internal.infra.observability import get_logger
from internal.transport.mcp.formatters.stocks import (
    format_stocks_aggregates,
    format_stocks_grouped,
    format_stocks_last_quote,
    format_stocks_open_close,
    format_stocks_previous_day,
    format_stocks_unified_snapshot,
)
from internal.transport.mcp.output_formats import format_output
from .filters import apply_filters
from .filter_utils import extract_list, replace_list
from .pagination_cache import make_cache_key, paginated_fetch
from .tools_common import api_request
from .tool_description_registry import tool_options
from .tools_error_handler import safe_tool
from .server import mcp

logger = get_logger(__name__)


@mcp.tool(**tool_options("get_stocks_aggregates"))
@safe_tool
async def get_stocks_aggregates(
    ticker: str,
    multiplier: int,
    timespan: str,
    from_date: str,
    to_date: str,
    adjusted: Optional[bool] = None,
    sort: Optional[str] = None,
    limit: Optional[int] = None,
    next: Optional[str] = None,
    min_volume: Optional[int] = None,
    chart_type: Literal["candlestick", "hollowCandle", "heikinAshi", "bar", "highLow", "hlcArea", "volumeCandle", "area", "baseline", "line", "stepLine", "lineWithMarkers", "histogram"] = "candlestick",
    output_type: int = 0
) -> Dict[str, Any]:
    """
    Args:
        ticker: Stock ticker symbol (e.g., AAPL)
        multiplier: Size of the timespan multiplier
        timespan: Size of the time window (e.g., day, hour, minute)
        from_date: Start date in YYYY-MM-DD format (e.g., 2025-01-01)
        to_date: End date in YYYY-MM-DD format (e.g., 2025-01-10)
        adjusted: Whether the results are adjusted for splits (optional, default: true)
        sort: Sort order - 'asc' or 'desc' (optional)
        limit: Maximum number of results to return (optional, default: 5000)
        next: Pagination token for next page (optional)
        min_volume: Drop bars below this volume threshold.
        chart_type: Chart visualization type (optional, default: "candlestick"). Options: candlestick, hollowCandle, heikinAshi, bar, highLow, hlcArea, volumeCandle, area, baseline, line, stepLine, lineWithMarkers, histogram
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    params = {
        "ticker": ticker,
        "multiplier": multiplier,
        "timespan": timespan,
        "from": from_date,
        "to": to_date
    }
    if adjusted is not None:
        params["adjusted"] = adjusted
    if sort:
        params["sort"] = sort
    if limit:
        params["limit"] = limit
    if next:
        params["next"] = next

    response = await api_request("GET", "/v1/stocks/aggs", params=params)
    response.raise_for_status()
    data = response.json()
    items = extract_list(data)
    items = apply_filters(items, min_volume=min_volume, fields_override={"volume": ("v", "volume")})
    data = replace_list(data, items)
    return format_output(format_stocks_aggregates(data, chart_type=chart_type), output_type)


@mcp.tool(**tool_options("get_stocks_open_close"))
@safe_tool
async def get_stocks_open_close(
    ticker: str,
    date: str,
    adjusted: Optional[bool] = None,
    output_type: int = 0
) -> Dict[str, Any]:
    """
    Args:
        ticker: Stock ticker symbol (e.g., AAPL)
        date: Date in YYYY-MM-DD format (e.g., 2025-01-10)
        adjusted: Whether the results are adjusted for splits (optional, default: true)
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    params = {"ticker": ticker, "date": date}
    if adjusted is not None:
        params["adjusted"] = adjusted
    response = await api_request("GET", "/v1/stocks/open-close", params=params)
    response.raise_for_status()
    data = response.json()
    return format_output(format_stocks_open_close(data), output_type)


@mcp.tool(**tool_options("get_stocks_previous_day"))
@safe_tool
async def get_stocks_previous_day(
    ticker: str,
    adjusted: Optional[bool] = None,
    output_type: int = 0
) -> Dict[str, Any]:
    """
    Args:
        ticker: Stock ticker symbol (e.g., AAPL)
        adjusted: Whether the results are adjusted for splits (optional, default: true)
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    params = {"ticker": ticker}
    if adjusted is not None:
        params["adjusted"] = adjusted
    response = await api_request("GET", "/v1/stocks/prev", params=params)
    response.raise_for_status()
    data = response.json()
    return format_output(format_stocks_previous_day(data), output_type)


@mcp.tool(**tool_options("get_stocks_unified_snapshot"))
@safe_tool
async def get_stocks_unified_snapshot(
    ticker: Optional[str] = None,
    type: Optional[str] = None,
    tickers_any_of: Optional[str] = None,
    ticker_from: Optional[str] = None,
    ticker_after: Optional[str] = None,
    ticker_to: Optional[str] = None,
    ticker_before: Optional[str] = None,
    order: Optional[str] = None,
    limit: Optional[int] = None,
    sort: Optional[str] = None,
    next: Optional[str] = None,
    min_price: Optional[float] = None,
    max_price: Optional[float] = None,
    min_volume: Optional[int] = None,
    min_change_pct: Optional[float] = None,
    max_change_pct: Optional[float] = None,
    output_type: int = 0
) -> Dict[str, Any]:
    """
    Args:
        ticker: Stock ticker symbol (e.g., AAPL) (optional)
        type: Type filter (e.g., stocks, options, indices) (optional)
        tickers_any_of: Comma-separated list of ticker symbols, max 250 (e.g., AAPL,TSLA,GOOG) (optional)
        ticker_from: Start ticker range (e.g., A) (optional)
        ticker_after: Ticker after (optional)
        ticker_to: End ticker range (e.g., Z) (optional)
        ticker_before: Ticker before (optional)
        order: Sort order - 'asc' or 'desc' (optional, default: asc)
        limit: Maximum number of results to return (optional, default: 250)
        sort: Field to sort by (optional, default: ticker)
        next: Pagination token for next page (optional)
        min_price: Lower bound on last price (USD).
        max_price: Upper bound on last price (USD).
        min_volume: Lower bound on session volume.
        min_change_pct: Lower bound on % change.
        max_change_pct: Upper bound on % change.
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    params = {}
    if ticker:
        params["ticker"] = ticker
    if type:
        params["type"] = type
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
    if order:
        params["order"] = order
    if limit:
        params["limit"] = limit
    if sort:
        params["sort"] = sort
    if next:
        params["next"] = next

    response = await api_request("GET", "/v1/stocks/unified-snapshot", params=params if params else None)
    response.raise_for_status()
    data = response.json()
    items = extract_list(data)
    items = apply_filters(
        items,
        min_price=min_price, max_price=max_price,
        min_volume=min_volume,
        min_change_pct=min_change_pct, max_change_pct=max_change_pct,
        fields_override={
            "price": ("session.close", "lastQuote.lastPrice", "lastPrice", "price"),
            "volume": ("session.volume", "volume", "v"),
            "change_pct": ("session.changePercent", "changePercent", "dp"),
        },
    )
    data = replace_list(data, items)
    return format_output(format_stocks_unified_snapshot(data), output_type)


@mcp.tool(**tool_options("get_stocks_last_quote"))
@safe_tool
async def get_stocks_last_quote(ticker: str, output_type: int = 0) -> Dict[str, Any]:
    """
    Args:
        ticker: Stock ticker symbol (e.g., AAPL)
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    params = {"ticker": ticker}
    response = await api_request("GET", "/v1/stocks/last-quote", params=params)
    response.raise_for_status()
    data = response.json()
    return format_output(format_stocks_last_quote(data), output_type)


@mcp.tool(**tool_options("get_stocks_grouped"))
@safe_tool
async def get_stocks_grouped(
    date: str,
    page: int = 1,
    page_size: int = 100,
    adjusted: Optional[bool] = None,
    include_otc: Optional[bool] = None,
    output_type: int = 0,
) -> Dict[str, Any]:
    """
    Args:
        date: Date in YYYY-MM-DD format (e.g., 2025-01-10)
        page: Page number to return (default 1)
        page_size: Number of results per page (1-100, default 100)
        adjusted: Whether the results are adjusted for splits (optional, default: true)
        include_otc: Include OTC securities in the response (optional, default: false)
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    date = date.strip()
    page = max(1, page)
    page_size = max(1, min(page_size, 100))

    # Upstream market data is shared by every caller, so the cache key carries
    # only the request parameters (same keying as main).
    filter_parts = [
        f"adj:{adjusted if adjusted is not None else ''}",
        f"otc:{include_otc if include_otc is not None else ''}",
    ]
    base_key = make_cache_key("stocks_grouped", date, *filter_parts)

    async def _fetch() -> List[Any]:
        params: Dict[str, Any] = {"date": date}
        if adjusted is not None:
            params["adjusted"] = adjusted
        if include_otc is not None:
            params["includeOtc"] = include_otc

        response = await api_request("GET", "/v1/stocks/grouped", params=params)
        response.raise_for_status()
        data = response.json()

        # Normalize to flat list
        if isinstance(data, list):
            return data
        if isinstance(data, dict):
            return data.get("results", [])
        return []

    # Cache hits are served from the stored dataset; only a miss calls upstream.
    page_data, total, page = await paginated_fetch(
        base_key=base_key,
        active_key=base_key,
        page=page,
        limit=page_size,
        fetch_fn=_fetch,
    )

    return format_output(
        format_stocks_grouped(
            page_data,
            page=page,
            page_size=page_size,
            total=total,
        ),
        output_type,
    )
