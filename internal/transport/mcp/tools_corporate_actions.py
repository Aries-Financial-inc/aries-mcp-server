"""Corporate Actions Tools for Finance.dev API.

This module contains corporate action-related tools including IPO calendar
and dividend history.
"""

from typing import Any, Dict, Optional

from internal.infra.observability import get_logger
from internal.transport.mcp.formatters.corporate_actions import (
    format_ipo_calendar,
    format_dividend_history,
)
from internal.transport.mcp.output_formats import format_output
from .filters import apply_filters
from .filter_utils import extract_list, replace_list
from .tools_common import api_request
from .server import mcp
from .tool_description_registry import tool_options
from .tools_error_handler import safe_tool

logger = get_logger(__name__)


@mcp.tool(**tool_options("get_ipo_calendar"))
@safe_tool
async def get_ipo_calendar(
    start_date: str,
    end_date: str,
    status: Optional[str] = None,
    min_price: Optional[float] = None,
    sector: Optional[str] = None,
    output_type: int = 0,
) -> Dict[str, Any]:
    """
    Args:
        start_date: Start date in YYYY-MM-DD format  (e.g., 2026-01-01)
        end_date: End date in YYYY-MM-DD format (e.g., 2026-01-31)
        status: CSV of IPO statuses (e.g. FILED, EXPECTED, PRICED, WITHDRAWN).
        min_price: Lower bound on expected price (USD).
        sector: Sector filter (case-insensitive equality).
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    params = {}

    params["from"] = start_date
    params["to"] = end_date

    response = await api_request("GET", "/v1/corporate-actions/ipo-calendar", params=params)
    response.raise_for_status()
    data = response.json()
    items = extract_list(data)
    items = apply_filters(
        items,
        status=status,
        min_price=min_price,
        sector=sector,
        fields_override={"price": ("price", "expectedPrice", "priceLow")},
    )
    data = replace_list(data, items)
    return format_output(format_ipo_calendar(data), output_type)


@mcp.tool(**tool_options("get_dividend_history"))
@safe_tool
async def get_dividend_history(
    ticker: Optional[str] = None,
    tickers_any_of: Optional[str] = None,
    ticker_from: Optional[str] = None,
    ticker_after: Optional[str] = None,
    ticker_to: Optional[str] = None,
    ticker_before: Optional[str] = None,
    ex_dividend_date: Optional[str] = None,
    ex_dividend_date_from: Optional[str] = None,
    ex_dividend_date_after: Optional[str] = None,
    ex_dividend_date_to: Optional[str] = None,
    ex_dividend_date_before: Optional[str] = None,
    frequency: Optional[int] = None,
    frequency_min: Optional[int] = None,
    frequency_above: Optional[int] = None,
    frequency_max: Optional[int] = None,
    frequency_below: Optional[int] = None,
    distribution_type: Optional[str] = None,
    distribution_types: Optional[str] = None,
    limit: Optional[int] = None,
    sort: Optional[str] = None,
    next: Optional[str] = None,
    output_type: int = 0,
) -> Dict[str, Any]:
    """
    Args:
        ticker: Single ticker symbol only (e.g., AAPL). For multiple symbols use tickers_any_of (optional)
        tickers_any_of: Comma-separated list of ticker symbols (e.g., AAPL,MSFT,GOOG) (optional)
        ticker_from: Filter tickers >= this value, inclusive (e.g., A) (optional)
        ticker_after: Filter tickers > this value, exclusive (e.g., A) (optional)
        ticker_to: Filter tickers <= this value, inclusive (e.g., Z) (optional)
        ticker_before: Filter tickers < this value, exclusive (e.g., Z) (optional)
        ex_dividend_date: Exact ex-dividend date in YYYY-MM-DD format (optional)
        ex_dividend_date_from: Ex-dividend dates on or after this date, YYYY-MM-DD (optional)
        ex_dividend_date_after: Ex-dividend dates after this date, exclusive, YYYY-MM-DD (optional)
        ex_dividend_date_to: Ex-dividend dates on or before this date, YYYY-MM-DD (optional)
        ex_dividend_date_before: Ex-dividend dates before this date, exclusive, YYYY-MM-DD (optional)
        frequency: Exact frequency (0=irregular, 1=annual, 4=quarterly, 12=monthly) (optional)
        frequency_min: Frequency >= this value (optional)
        frequency_above: Frequency > this value, exclusive (optional)
        frequency_max: Frequency <= this value (optional)
        frequency_below: Frequency < this value, exclusive (optional)
        distribution_type: Exact type - recurring, special, supplemental, irregular, unknown (optional)
        distribution_types: Comma-separated list of distribution types (e.g., recurring,special) (optional)
        limit: Maximum number of results, 1-5000 (optional)
        sort: Comma-separated sort columns with .asc/.desc (default: ticker.asc) (optional)
        next: Pagination cursor from a previous response (optional)
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    query_params = {}
    if ticker:
        query_params["ticker"] = ticker
    if tickers_any_of:
        query_params["tickersAnyOf"] = tickers_any_of
    if ticker_from:
        query_params["tickerFrom"] = ticker_from
    if ticker_after:
        query_params["tickerAfter"] = ticker_after
    if ticker_to:
        query_params["tickerTo"] = ticker_to
    if ticker_before:
        query_params["tickerBefore"] = ticker_before
    if ex_dividend_date:
        query_params["exDividendDate"] = ex_dividend_date
    if ex_dividend_date_from:
        query_params["exDividendDateFrom"] = ex_dividend_date_from
    if ex_dividend_date_after:
        query_params["exDividendDateAfter"] = ex_dividend_date_after
    if ex_dividend_date_to:
        query_params["exDividendDateTo"] = ex_dividend_date_to
    if ex_dividend_date_before:
        query_params["exDividendDateBefore"] = ex_dividend_date_before
    if frequency is not None:
        query_params["frequency"] = frequency
    if frequency_min is not None:
        query_params["frequencyMin"] = frequency_min
    if frequency_above is not None:
        query_params["frequencyAbove"] = frequency_above
    if frequency_max is not None:
        query_params["frequencyMax"] = frequency_max
    if frequency_below is not None:
        query_params["frequencyBelow"] = frequency_below
    if distribution_type:
        query_params["distributionType"] = distribution_type
    if distribution_types:
        query_params["distributionTypes"] = distribution_types
    if limit:
        query_params["limit"] = limit
    if sort:
        query_params["sort"] = sort
    if next:
        query_params["next"] = next

    response = await api_request("GET", "/v1/corporate-actions/dividends", params=query_params if query_params else None)
    response.raise_for_status()
    data = response.json()
    return format_output(format_dividend_history(data), output_type)
