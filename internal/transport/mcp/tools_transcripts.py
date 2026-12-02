"""Transcripts Tools for Finance.dev API.

This module contains tools for fetching earnings call transcripts,
live earnings call events, and investor presentations.
"""

from typing import Any, Dict, Optional

from internal.infra.observability import get_logger
from internal.transport.mcp.formatters.transcripts import (
    format_earnings_call_live,
    format_list_stock_transcripts,
    format_presentation,
    format_transcript,
)
from internal.transport.mcp.output_formats import format_output
from .filters import apply_filters
from .filter_utils import extract_list, replace_list
from .pagination import attach_pagination, fetch_all_pages, page_window
from .tools_common import api_request
from .tool_description_registry import tool_options
from .tools_error_handler import safe_tool
from .server import mcp

logger = get_logger(__name__)


@mcp.tool(**tool_options("list_stock_transcripts"))
@safe_tool
async def list_stock_transcripts(
    symbol: str,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    category: Optional[str] = None,
    page: Optional[int] = None,
    limit: Optional[int] = None,
    output_type: int = 0,
) -> Dict[str, Any]:
    """
    Args:
        symbol: The trading symbol (e.g., AAPL, MSFT)
        date_from: Lower bound on transcript date (YYYY-MM-DD).
        date_to: Upper bound on transcript date (YYYY-MM-DD).
        category: CSV of quarter codes (e.g. "Q1,Q2,Q3,Q4"); case-insensitive.
        page: Page number, from 1 (optional)
        limit: Rows per page, max 100 (optional)
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    fetched = await fetch_all_pages(
        path="/v1/stock/transcripts/list", base_params={"symbol": symbol},
    )
    if category:
        # ``quarter`` is an int (1-4, 0 for special calls); accept "Q1" or "1".
        category = ",".join(t.strip().upper().removeprefix("Q") for t in category.split(","))
    items = apply_filters(
        fetched.rows,
        date_from=date_from,
        date_to=date_to,
        category=category,
        fields_override={
            "date": ("time", "date", "transcriptDate", "callDate"),
            "category": ("quarter", "period", "category"),
        },
    )
    window, meta = page_window(items, page, limit)
    data = replace_list(fetched.raw_first_page, window)
    return format_output(attach_pagination(format_list_stock_transcripts(data), meta), output_type)


@mcp.tool(**tool_options("get_transcript"))
@safe_tool
async def get_transcript(id: str, output_type: int = 0) -> Dict[str, Any]:
    """
    Args:
        id: The transcript ID (e.g., AAPL_162777)
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    response = await api_request("GET", "/v1/stock/transcripts", params={"id": id})
    response.raise_for_status()
    data = response.json()
    return format_output(format_transcript(data), output_type)


@mcp.tool(**tool_options("get_earnings_call_live"))
@safe_tool
async def get_earnings_call_live(from_date: str, to_date: str, output_type: int = 0) -> Dict[str, Any]:
    """
    Args:
        from_date: Start date in YYYY-MM-DD format (e.g., 2024-11-01)
        to_date: End date in YYYY-MM-DD format (e.g., 2024-11-07)
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    params = {"from": from_date, "to": to_date}
    response = await api_request("GET", "/v1/stock/earnings-call-live", params=params)
    response.raise_for_status()
    data = response.json()
    return format_output(format_earnings_call_live(data), output_type)


@mcp.tool(**tool_options("get_presentation"))
@safe_tool
async def get_presentation(symbol: str, output_type: int = 0) -> Dict[str, Any]:
    """
    Args:
        symbol: The trading symbol (e.g., AAPL, MSFT)
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    response = await api_request("GET", "/v1/stock/presentation", params={"symbol": symbol})
    response.raise_for_status()
    data = response.json()
    return format_output(format_presentation(data), output_type)
