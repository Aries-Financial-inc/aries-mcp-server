"""Signals Tools for Finance.dev API.

This module contains signal-related tools including bull/bear signals.
"""

from typing import Any, Dict, Optional

from internal.infra.observability import get_logger
from internal.transport.mcp.formatters.signals import format_bull_bear_signals
from internal.transport.mcp.output_formats import format_output
from .filters import apply_filters
from .filter_utils import extract_list, replace_list
from .tools_common import api_request
from .server import mcp
from .tool_description_registry import tool_options
from .tools_error_handler import safe_tool

logger = get_logger(__name__)


@mcp.tool(**tool_options("get_bull_bear_signals"))
@safe_tool
async def get_bull_bear_signals(
    symbols: str,
    category: Optional[str] = None,
    output_type: int = 0,
) -> Dict[str, Any]:
    """
    Args:
        symbols: Comma-separated list of trading symbols (e.g., AAPL,MSFT)
        category: CSV signal direction (e.g. "bullish,bearish"); case-insensitive.
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    params = {"symbols": symbols}
    response = await api_request("GET", "/v1/signals/bull-bear", params=params)
    response.raise_for_status()
    data = response.json()
    items = extract_list(data)
    items = apply_filters(items, category=category, fields_override={"category": ("signal", "direction", "category")})
    data = replace_list(data, items)
    return format_output(format_bull_bear_signals(data), output_type)
