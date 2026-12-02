"""Calendar Tools for Finance.dev API.

This module contains calendar-related tools including economics calendar,
earnings calendar, conference calls, and mergers & acquisitions.
"""

from typing import Any, Dict, Optional

from internal.infra.observability import get_logger
from internal.transport.mcp.formatters.calendar import (
    format_economics_calendar,
    format_historical_economic_indicator,
)
from internal.transport.mcp.formatters.earnings import (
    format_earnings_calendar,
    format_conference_calls_calendar,
    format_mergers_acquisitions_calendar,
)
from .filters import apply_filters, apply_sort
from .filter_utils import replace_list
from .pagination import completeness_of, fetch_all_pages
from .tools_common import api_request
from .server import mcp
from .tool_description_registry import tool_options
from .tools_error_handler import safe_tool
from internal.transport.mcp.output_formats import format_output

logger = get_logger(__name__)


def _with_completeness(result: Dict[str, Any], fetched) -> Dict[str, Any]:
    """Surface the upstream page cap instead of implying exhaustive evidence.

    The note goes in table.metadata, never a top-level key (plan 41/21 F3).
    """
    note = completeness_of(fetched)
    if note:
        result["table"].setdefault("metadata", {}).update({"truncated": True, "completeness": note})
    return result


@mcp.tool(**tool_options("get_economics_calendar"))
@safe_tool
async def get_economics_calendar(
    date: str,
    importance: Optional[int] = None,
    category: Optional[str] = None,
    output_type: int = 0,
) -> Dict[str, Any]:
    """
    Args:
        date: Date in YYYY-MM-DD format. Returns economic events for a single day only. Call multiple times for a date range.
        importance: Minimum importance score (1=low, 2=medium, 3=high).
        category: Country filter on the full name (CSV; case-insensitive). E.g. "United States".
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    fetched = await fetch_all_pages(path="/v1/calendars/economics", base_params={"date": date})
    items = apply_filters(
        fetched.rows, importance=importance, category=category,
        fields_override={"category": ("country", "region", "category")},
    )
    data = replace_list(fetched.raw_first_page, items)
    result = _with_completeness(format_economics_calendar(data), fetched)
    return format_output(result, output_type)


@mcp.tool(**tool_options("get_historical_economic_indicator"))
@safe_tool
async def get_historical_economic_indicator(
    symbol: str,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    output_type: int = 0,
) -> Dict[str, Any]:
    """
    Args:
        symbol: Economic indicator symbol (e.g., 'USURTOT' for US unemployment rate, 'USAGDPCP' for US GDP, 'USCPIYOY' for US inflation rate)
        date_from: Lower bound for the observation date (YYYY-MM-DD), optional.
        date_to: Upper bound for the observation date (YYYY-MM-DD), optional.
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    fetched = await fetch_all_pages(path=f"/v1/calendars/historical/{symbol}")
    items = apply_filters(
        fetched.rows, date_from=date_from, date_to=date_to,
        fields_override={"date": ("dateTime", "date", "period", "asOfDate")},
    )
    items = apply_sort(items, "dateTime", "asc")  # chronological, for charts (plan 41/21 D1)
    data = replace_list(fetched.raw_first_page, items)
    result = _with_completeness(format_historical_economic_indicator(data, symbol), fetched)
    return format_output(result, output_type)


@mcp.tool(**tool_options("get_earnings_calendar"))
@safe_tool
async def get_earnings_calendar(
    from_date: str,
    to_date: str,
    symbol: Optional[str] = None,
    importance: Optional[int] = None,
    sector: Optional[str] = None,
    output_type: int = 0,
) -> Dict[str, Any]:
    """
    Args:
        from_date: Start date in YYYY-MM-DD format (e.g., 2026-01-01)
        to_date: End date in YYYY-MM-DD format (e.g., 2026-01-31)
        symbol: Symbol to filter by example: AAPL, MSFT, GOOGL, etc. (optional)
        importance: Ignored; earnings rows carry no importance score.
        sector: Ignored; earnings rows carry no sector.
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    params = {"from": from_date, "to": to_date}
    if symbol:
        params["symbol"] = symbol
    fetched = await fetch_all_pages(path="/v1/calendars/earnings", base_params=params)
    # importance/sector stay accepted (aries-web-app widgets retain them) but are
    # not applied: filtering on a field no row has emptied every result.
    data = replace_list(fetched.raw_first_page, fetched.rows)
    return format_output(format_earnings_calendar(data), output_type)


@mcp.tool(**tool_options("get_conference_calls_calendar"))
@safe_tool
async def get_conference_calls_calendar(
    date_from: Optional[str],
    date_to: Optional[str],
    tickers: Optional[str] = None,
    page: Optional[int] = 0,
    page_size: Optional[int] = 100,
    output_type: int = 0
) -> Dict[str, Any]:
    """
    Args:
        date_from: Start date in YYYY-MM-DD format (e.g., 2025-01-01) (optional)
        date_to: End date in YYYY-MM-DD format (e.g., 2025-12-31) (optional)
        tickers: Comma-separated list of tickers to filter by (e.g., AAPL, MSFT) (optional)
        page: Page number for pagination (default: 0) Keep this default value as 0 (optional)
        page_size: Number of results per page (default: 100) Keep this default value as 100 (optional)
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    params = {
        "dateFrom": date_from,
        "dateTo": date_to,
        "page": page,
        "pageSize": page_size
    }
    if tickers:
        params["tickers"] = tickers
    response = await api_request("GET", "/v1/calendars/conference-calls", params=params)
    response.raise_for_status()
    data = response.json()
    return format_output(format_conference_calls_calendar(data), output_type)


@mcp.tool(**tool_options("get_mergers_acquisitions_calendar"))
@safe_tool
async def get_mergers_acquisitions_calendar(
    date_from: Optional[str],
    date_to: Optional[str],
    tickers: Optional[str] = None,
    page: Optional[int] = 0,
    page_size: Optional[int] = 50,
    status: Optional[str] = None,
    min_value: Optional[float] = None,
    output_type: int = 0,
) -> Dict[str, Any]:
    """
    Args:
        date_from: Start date in YYYY-MM-DD format (e.g., 2025-01-01) (optional)
        date_to: End date in YYYY-MM-DD format (e.g., 2025-12-31) (optional)
        tickers: Comma-separated list of tickers to filter by (e.g., AAPL, MSFT) (optional)
        page: Page number for pagination (default: 0) Keep this default value as 0 (optional)
        page_size: Number of results per page (default: 50) Keep this default value as 50 (optional)
        status: CSV of deal statuses (e.g. ANNOUNCED, PENDING, CLOSED).
        min_value: Lower bound on deal value (USD).
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    params = {
        "dateFrom": date_from,
        "dateTo": date_to,
        "page": page,
        "pageSize": page_size
    }
    if tickers:
        params["tickers"] = tickers
    list_keys = ("mergersAcquisitions",)
    fetched = await fetch_all_pages(
        path="/v1/calendars/mergers-acquisitions", base_params=params,
        list_keys=list_keys,
    )
    items = apply_filters(
        fetched.rows, status=status, min_value=min_value,
        fields_override={
            "status": ("dealStatus", "status"),
            "value": ("dealSize", "dealValue", "value", "amount"),
        },
    )
    data = replace_list(fetched.raw_first_page, items, keys=list_keys)
    return format_output(format_mergers_acquisitions_calendar(data), output_type)
