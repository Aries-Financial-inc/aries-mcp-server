"""Filings Tools for Finance.dev API.

This module contains filing-related tools including SEC filings
and filing similarity index.
"""

from typing import Any, Dict, Optional

from internal.infra.observability import get_logger
from internal.transport.mcp.formatters.filings import (
    format_sec_filings,
    format_filing_similarity_index,
)
from internal.transport.mcp.output_formats import format_output
from .filter_utils import replace_list
from .pagination import attach_pagination, fetch_all_pages, page_window
from .tools_common import api_request
from .server import mcp
from .tool_description_registry import tool_options
from .tools_error_handler import safe_tool

logger = get_logger(__name__)


@mcp.tool(**tool_options("get_sec_filings"))
@safe_tool
async def get_sec_filings(
    symbol: Optional[str] = None,
    cik: Optional[str] = None,
    access_number: Optional[str] = None,
    form: Optional[str] = None,
    from_date: Optional[str] = None,
    to_date: Optional[str] = None,
    page: Optional[int] = None,
    limit: Optional[int] = None,
    output_type: int = 0,
) -> Dict[str, Any]:
    """
    Args:
        symbol: The trading symbol (e.g., AAPL, MSFT). Optional if cik is provided.
        cik: Central Index Key (optional if symbol is provided) (e.g., 320193)
        access_number: SEC access number to filter by a specific filing (optional)
        form: Form/schedule type to filter by (e.g. "10-K", "SC 13G", "DEF 14A") (optional)
        from_date: Start date in YYYY-MM-DD format (optional)
        to_date: End date in YYYY-MM-DD format (optional)
        page: Page number, from 1 (optional)
        limit: Rows per page, max 100 (optional)
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    params = {}
    if symbol:
        params["symbol"] = symbol
    if cik:
        params["cik"] = cik
    if access_number:
        params["accessNumber"] = access_number
    if form:
        params["form"] = form
    if from_date:
        params["from"] = from_date
    if to_date:
        params["to"] = to_date

    fetched = await fetch_all_pages(path="/v1/filings/sec", base_params=params)
    window, meta = page_window(fetched.rows, page, limit)
    data = replace_list(fetched.raw_first_page, window)
    return format_output(attach_pagination(format_sec_filings(data), meta), output_type)


@mcp.tool(**tool_options("get_filing_similarity_index"))
@safe_tool
async def get_filing_similarity_index(symbol: Optional[str], cik: Optional[str] = None, output_type: int = 0) -> Dict[str, Any]:
    """
    Args:
        symbol: The trading symbol (e.g., AAPL, MSFT)
        cik: CIK (optional) (e.g., 320193)
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    params = {}
    if symbol:
        params["symbol"] = symbol
    response = await api_request("GET", "/v1/filings/similarity-index", params=params if params else None)
    response.raise_for_status()
    data = response.json()
    return format_output(format_filing_similarity_index(data), output_type)
