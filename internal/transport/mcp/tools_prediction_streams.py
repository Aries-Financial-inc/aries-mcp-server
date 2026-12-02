"""MCP tools for bounded prediction stream snapshots (live prices, orders, positions).

Each tool reads a finite SSE window and returns the current view plus stream
metadata. Registration is on the primary ``mcp`` server only.
"""

from typing import Any, Dict, Literal, Optional

from internal.transport.mcp.output_formats import format_output
from internal.transport.mcp.prediction_streams import (
    get_prediction_live_prices_impl,
    get_prediction_order_updates_impl,
    get_prediction_positions_impl,
)

from .server import mcp
from .tool_description_registry import tool_options
from .tools_error_handler import safe_tool


def _output(viz_json: Dict[str, Any], output_type: int) -> Dict[str, Any]:
    """``format_output`` that keeps the payload's root fields (stream, data, warnings)."""
    extras = {k: v for k, v in viz_json.items() if k not in ("table", "chartHints")}
    return {**format_output(viz_json, output_type), **extras}


@mcp.tool(**tool_options("get_prediction_live_prices"))
@safe_tool
async def get_prediction_live_prices(
    symbols: Optional[str] = None,
    events: Optional[str] = None,
    mode: Literal["snapshot", "updates"] = "snapshot",
    wait_seconds: float = 5,
    max_events: int = 100,
    output_type: int = 0,
) -> Dict[str, Any]:
    result = await get_prediction_live_prices_impl(
        symbols=symbols,
        events=events,
        mode=mode,
        wait_seconds=wait_seconds,
        max_events=max_events,
    )
    return _output(result, output_type)


@mcp.tool(**tool_options("get_prediction_order_updates"))
@safe_tool
async def get_prediction_order_updates(
    account_id: str,
    mode: Literal["snapshot", "updates"] = "snapshot",
    wait_seconds: float = 5,
    max_events: int = 100,
    output_type: int = 0,
) -> Dict[str, Any]:
    result = await get_prediction_order_updates_impl(
        account_id=account_id,
        mode=mode,
        wait_seconds=wait_seconds,
        max_events=max_events,
    )
    return _output(result, output_type)


@mcp.tool(**tool_options("get_prediction_positions"))
@safe_tool
async def get_prediction_positions(
    account_id: str,
    mode: Literal["snapshot", "updates"] = "snapshot",
    wait_seconds: float = 5,
    max_events: int = 100,
    include_valuation: bool = False,
    output_type: int = 0,
) -> Dict[str, Any]:
    result = await get_prediction_positions_impl(
        account_id=account_id,
        mode=mode,
        wait_seconds=wait_seconds,
        max_events=max_events,
        include_valuation=include_valuation,
    )
    return _output(result, output_type)
