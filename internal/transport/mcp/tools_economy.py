"""Economy Tools for Finance.dev API.

This module contains economy-related tools including inflation data,
inflation expectations, and treasury yields.
"""

from typing import Any, Dict, Optional
from urllib.parse import parse_qs, urlparse

from internal.infra.finance_api.http_context import record_upstream_truncation
from internal.infra.observability import get_logger
from internal.transport.mcp.formatters.economy import (
    format_inflation,
    format_inflation_expectations,
    format_treasury_yields,
)
from internal.transport.mcp.output_formats import format_output
from .filters import apply_filters, apply_sort
from .filter_utils import extract_list, replace_list
from .tools_common import api_request
from .server import mcp
from .tool_description_registry import tool_options
from .tools_error_handler import safe_tool

logger = get_logger(__name__)

_PAGE_LIMIT = 500
_MAX_PAGES = 20


def _next_token(page: Any) -> Optional[str]:
    next_url = page.get("nextUrl") if isinstance(page, dict) else None
    return parse_qs(urlparse(next_url or "").query).get("next", [None])[0]


async def _rows_across_pages(path: str, first_page: Any) -> tuple[list, bool]:
    """Return the rows of ``first_page`` plus every page its ``nextUrl`` chain links to,
    and whether the page cap stopped the walk.

    These endpoints return oldest-first pages linked by ``nextUrl`` (``?next=<token>``),
    which ``fetch_all_pages`` does not follow: page 1 alone ends decades ago, so recent
    date windows came back empty.
    """
    rows = list(extract_list(first_page))
    cursor = _next_token(first_page)
    for _ in range(_MAX_PAGES - 1):
        if not cursor:
            return rows, False
        response = await api_request("GET", path, params={"limit": _PAGE_LIMIT, "next": cursor})
        response.raise_for_status()
        page = response.json()
        rows.extend(extract_list(page))
        cursor = _next_token(page)
    truncated = bool(cursor)
    if truncated:
        record_upstream_truncation(pages_walked=_MAX_PAGES, fetched_count=len(rows))
        logger.warning("%s: hit max upstream pages (%d); result truncated", path, _MAX_PAGES)
    return rows, truncated


@mcp.tool(**tool_options("get_inflation"))
@safe_tool
async def get_inflation(
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    output_type: int = 0,
) -> Dict[str, Any]:
    """
    Args:
        date_from: Lower bound on observation date (YYYY-MM-DD).
        date_to: Upper bound on observation date (YYYY-MM-DD).
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    response = await api_request("GET", "/v1/economy/inflation", params={"limit": _PAGE_LIMIT})
    response.raise_for_status()
    first_page = response.json()
    rows, _truncated = await _rows_across_pages("/v1/economy/inflation", first_page)
    items = apply_filters(
        rows, date_from=date_from, date_to=date_to,
        fields_override={"date": ("date", "period", "asOfDate")},
    )
    items = apply_sort(items, "date", "asc")  # oldest first, the order charts need
    data = replace_list(first_page, items)
    return format_output(format_inflation(data), output_type)


@mcp.tool(**tool_options("get_inflation_expectations"))
@safe_tool
async def get_inflation_expectations(
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    output_type: int = 0,
) -> Dict[str, Any]:
    """
    Args:
        date_from: Lower bound on observation date (YYYY-MM-DD).
        date_to: Upper bound on observation date (YYYY-MM-DD).
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    response = await api_request("GET", "/v1/economy/inflation-expectations", params={"limit": _PAGE_LIMIT})
    response.raise_for_status()
    first_page = response.json()
    rows, _truncated = await _rows_across_pages("/v1/economy/inflation-expectations", first_page)
    items = apply_filters(
        rows, date_from=date_from, date_to=date_to,
        fields_override={"date": ("date", "period", "asOfDate")},
    )
    items = apply_sort(items, "date", "asc")  # oldest first, the order charts need
    data = replace_list(first_page, items)
    return format_output(format_inflation_expectations(data), output_type)


@mcp.tool(**tool_options("get_treasury_yields"))
@safe_tool
async def get_treasury_yields( date: Optional[str] = None,
    dates: Optional[str] = None,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    date_after: Optional[str] = None,
    date_before: Optional[str] = None,
    limit: Optional[int] = None,
    sort: Optional[str] = None,
    output_type: int = 0) -> Dict[str, Any]:
    """
    Args:
        date: Exact date in YYYY-MM-DD format
        dates: Comma-separated list of dates
        date_from: Date >= this value (inclusive)
        date_to: Date <= this value (inclusive)
        date_after: Date > this value (exclusive)
        date_before: Date < this value (exclusive)
        limit: Maximum number of results
        sort: Sort field   
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    params = {}
    if date:
        params["date"] = date
    if dates:
        params["dates"] = dates
    if date_from:
        params["dateFrom"] = date_from
    if date_to:
        params["dateTo"] = date_to
    if date_after:
        params["dateAfter"] = date_after
    if date_before:
        params["dateBefore"] = date_before
    if limit is not None:
        params["limit"] = limit
    if sort:
        params["sort"] = sort

    response = await api_request("GET", "/v1/economy/treasury-yields", params=params)
    response.raise_for_status()
    data = response.json()
    return format_output(format_treasury_yields(data), output_type)
