"""Company Tools for Finance.dev API.

This module contains company-related tools including company profile,
executives, peer companies, and metrics.
"""

from typing import Any, Dict, Optional

from internal.infra.observability import get_logger
from internal.transport.mcp.formatters.company import (
    format_company_profile,
    format_company_executives,
    format_peer_companies,
    format_company_metrics,
)
from internal.transport.mcp.output_formats import format_output
from .tools_common import api_request
from .server import mcp
from .tool_description_registry import tool_options
from .tools_error_handler import safe_tool

logger = get_logger(__name__)


@mcp.tool(**tool_options("get_company_profile"))
@safe_tool
async def get_company_profile(symbol: str, isin: Optional[str] = None, cusip: Optional[str] = None, output_type: int = 0) -> Dict[str, Any]:
    """
    Args:
        symbol: The trading symbol (e.g., AAPL, MSFT)
        isin: ISIN (optional)
        cusip: CUSIP (optional)
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    query_params = {"symbol": symbol}
    if isin:
        query_params["isin"] = isin
    if cusip:
        query_params["cusip"] = cusip
    response = await api_request("GET", "/v1/company/profile", params=query_params)
    response.raise_for_status()
    data = response.json()
    return format_output(format_company_profile(data), output_type)


@mcp.tool(**tool_options("get_company_executives"))
@safe_tool
async def get_company_executives(
    symbol: str,
    category: Optional[str] = None,
    output_type: int = 0,
) -> Dict[str, Any]:
    """
    Args:
        symbol: The trading symbol (e.g., AAPL, MSFT)
        category: CSV of position keywords to keep (case-insensitive substring on 'position', e.g. "CEO,CFO").
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    response = await api_request("GET", "/v1/company/executive", params={"symbol": symbol})
    response.raise_for_status()
    data = response.json()
    if category and isinstance(data, dict):
        rows = data.get("executives") or []
        # Upstream sometimes echoes the name into `position` instead of a title;
        # with no real titles to match on, filtering would drop every row.
        has_titles = isinstance(rows, list) and any(
            isinstance(e, dict) and e.get("position") and e.get("position") != e.get("name")
            for e in rows
        )
        if has_titles:
            wanted = {p.strip().upper() for p in category.split(",") if p.strip()}
            rows = [e for e in rows if isinstance(e, dict)
                    and any(w in str(e.get("position", "")).upper() for w in wanted)]
            data = {**data, "executives": rows}
    return format_output(format_company_executives(data), output_type)


@mcp.tool(**tool_options("get_peer_companies"))
@safe_tool
async def get_peer_companies(symbol: str, output_type: int = 0) -> Dict[str, Any]:
    """
    Args:
        symbol: The trading symbol (e.g., AAPL, MSFT)
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    response = await api_request("GET", "/v1/company/peers", params={"symbol": symbol})
    response.raise_for_status()
    data = response.json()
    return format_output(format_peer_companies(data), output_type)


@mcp.tool(**tool_options("get_company_metrics"))
@safe_tool
async def get_company_metrics(symbol: str, metric: str, output_type: int = 0) -> Dict[str, Any]:
    """
    Args:
        symbol: The trading symbol (e.g., AAPL, MSFT)
        metric: The metric to get default price, available options (all, price, valuation, margin).
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    response = await api_request("GET", "/v1/company/metrics", params={"symbol": symbol, "metric": metric})
    response.raise_for_status()
    data = response.json()
    return format_output(format_company_metrics(data), output_type)
