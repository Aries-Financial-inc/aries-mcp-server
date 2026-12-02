"""Prediction order tools for the public MCP. Every tool takes an explicit account_id.

Implementations, validation and formatters live in prediction_orders.py. These
wrappers register the tools and apply output_type.
"""

from typing import Any, Dict, Optional

from .output_formats import format_output
from .prediction_orders import (
    cancel_prediction_order_impl,
    get_prediction_mass_cancel_impl,
    get_prediction_order_impl,
    list_prediction_mass_cancels_impl,
    list_prediction_order_history_impl,
    list_prediction_orders_impl,
    mass_cancel_prediction_orders_impl,
    place_prediction_order_impl,
    replace_prediction_order_impl,
)
from .server import mcp
from .tool_description_registry import tool_options
from .tools_error_handler import safe_tool


def _output(viz_json: Dict[str, Any], output_type: int) -> Dict[str, Any]:
    """``format_output`` that keeps the payload's root fields (summary, pagination, ...)."""
    extras = {k: v for k, v in viz_json.items() if k not in ("table", "chartHints")}
    return {**format_output(viz_json, output_type), **extras}


@mcp.tool(**tool_options("list_prediction_orders"))
@safe_tool
async def list_prediction_orders(
    account_id: str,
    status: Optional[str] = None,
    symbol: Optional[str] = None,
    placed_by: Optional[str] = None,
    limit: Optional[int] = None,
    cursor: Optional[str] = None,
    output_type: int = 0,
) -> Dict[str, Any]:
    """Current prediction orders for one account.

    Args:
        account_id: Account to read (required).
        status: "open" or comma-separated order states (pending_new, new,
            partially_filled, filled, canceled, rejected, expired, done_for_day, unknown).
        symbol: Only orders on this contract symbol.
        placed_by: Only orders placed by this user.
        limit: Orders per page (clamped to 200).
        cursor: nextCursor from the previous page.
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    viz_json = await list_prediction_orders_impl(
        account_id,
        status=status,
        symbol=symbol,
        placed_by=placed_by,
        limit=limit,
        cursor=cursor,
    )
    return _output(viz_json, output_type)


@mcp.tool(**tool_options("list_prediction_order_history"))
@safe_tool
async def list_prediction_order_history(
    account_id: str,
    status: Optional[str] = None,
    symbol: Optional[str] = None,
    placed_by: Optional[str] = None,
    limit: Optional[int] = None,
    cursor: Optional[str] = None,
    from_date: Optional[str] = None,
    to_date: Optional[str] = None,
    output_type: int = 0,
) -> Dict[str, Any]:
    """Historical prediction orders for one account.

    Args:
        account_id: Account to read (required).
        status: "open" or comma-separated order states.
        symbol: Only orders on this contract symbol.
        placed_by: Only orders placed by this user.
        limit: Orders per page (clamped to 200).
        cursor: nextCursor from the previous page.
        from_date: RFC3339 with timezone; inclusive lower bound on creation time.
        to_date: RFC3339 with timezone; exclusive upper bound on creation time.
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    viz_json = await list_prediction_order_history_impl(
        account_id,
        status=status,
        symbol=symbol,
        placed_by=placed_by,
        limit=limit,
        cursor=cursor,
        from_date=from_date,
        to_date=to_date,
    )
    return _output(viz_json, output_type)


@mcp.tool(**tool_options("get_prediction_order"))
@safe_tool
async def get_prediction_order(
    account_id: str,
    order_id: str,
    detail_limit: int = 100,
    detail_cursor: Optional[str] = None,
    output_type: int = 0,
) -> Dict[str, Any]:
    """One prediction order with its reports and events, in bounded pages.

    Args:
        account_id: Account that owns the order (required).
        order_id: Order UUID.
        detail_limit: Reports and events per page (1-500, default 100).
        detail_cursor: detail_cursor from the previous page of this order.
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    viz_json = await get_prediction_order_impl(
        account_id,
        order_id,
        detail_limit=detail_limit,
        detail_cursor=detail_cursor,
    )
    return _output(viz_json, output_type)


@mcp.tool(**tool_options("get_prediction_mass_cancel"))
@safe_tool
async def get_prediction_mass_cancel(
    account_id: str,
    mass_cancel_id: str,
    output_type: int = 0,
) -> Dict[str, Any]:
    """One mass-cancel request and the venue's response.

    Args:
        account_id: Account that submitted the request (required).
        mass_cancel_id: Mass-cancel request UUID.
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    viz_json = await get_prediction_mass_cancel_impl(account_id, mass_cancel_id)
    return _output(viz_json, output_type)


@mcp.tool(**tool_options("list_prediction_mass_cancels"))
@safe_tool
async def list_prediction_mass_cancels(
    account_id: str,
    limit: Optional[int] = None,
    cursor: Optional[str] = None,
    output_type: int = 0,
) -> Dict[str, Any]:
    """Mass-cancel requests for one account, newest first.

    Args:
        account_id: Account to read (required).
        limit: Requests per page (clamped to 200).
        cursor: nextCursor from the previous page.
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    viz_json = await list_prediction_mass_cancels_impl(account_id, limit=limit, cursor=cursor)
    return _output(viz_json, output_type)


@mcp.tool(**tool_options("place_prediction_order"))
@safe_tool
async def place_prediction_order(
    account_id: str,
    symbol: str,
    outcome: str,
    side: str,
    order_type: str,
    time_in_force: str,
    quantity: str,
    price: str,
    idempotency_key: str,
    stop_price: Optional[str] = None,
    expire_time: Optional[str] = None,
    client_order_ref: Optional[str] = None,
    output_type: int = 0,
) -> Dict[str, Any]:
    """Submit a prediction order. Not retried automatically.

    Args:
        account_id: Account to trade (required).
        symbol: Contract symbol, e.g. "HORC_1126_Republican".
        outcome: YES or NO.
        side: buy (sell is not enabled).
        order_type: limit or stop_limit.
        time_in_force: day, gtc, ioc, fok or gtd (gtd requires expire_time).
        quantity: Positive decimal string.
        price: Positive decimal string.
        idempotency_key: Stable printable-ASCII key (1-255 characters); reuse it with
            identical terms when retrying.
        stop_price: Positive decimal string; required for stop_limit.
        expire_time: RFC3339 with timezone; required for gtd.
        client_order_ref: Optional caller reference.
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    viz_json = await place_prediction_order_impl(
        account_id,
        symbol,
        outcome,
        side,
        order_type,
        time_in_force,
        quantity,
        price,
        idempotency_key,
        stop_price=stop_price,
        expire_time=expire_time,
        client_order_ref=client_order_ref,
    )
    return _output(viz_json, output_type)


@mcp.tool(**tool_options("replace_prediction_order"))
@safe_tool
async def replace_prediction_order(
    account_id: str,
    order_id: str,
    quantity: Optional[str] = None,
    price: Optional[str] = None,
    stop_price: Optional[str] = None,
    time_in_force: Optional[str] = None,
    expire_time: Optional[str] = None,
    output_type: int = 0,
) -> Dict[str, Any]:
    """Request changed terms on a working order. Omitted terms stay unchanged.

    Args:
        account_id: Account that owns the order (required).
        order_id: Order UUID.
        quantity: New total quantity (positive decimal string).
        price: New price (positive decimal string).
        stop_price: New stop price (positive decimal string).
        time_in_force: day, gtc, ioc, fok or gtd.
        expire_time: RFC3339 with timezone.
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    viz_json = await replace_prediction_order_impl(
        account_id,
        order_id,
        quantity=quantity,
        price=price,
        stop_price=stop_price,
        time_in_force=time_in_force,
        expire_time=expire_time,
    )
    return _output(viz_json, output_type)


@mcp.tool(**tool_options("cancel_prediction_order"))
@safe_tool
async def cancel_prediction_order(
    account_id: str,
    order_id: str,
    output_type: int = 0,
) -> Dict[str, Any]:
    """Request full cancellation of one working order.

    Args:
        account_id: Account that owns the order (required).
        order_id: Order UUID.
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    viz_json = await cancel_prediction_order_impl(account_id, order_id)
    return _output(viz_json, output_type)


@mcp.tool(**tool_options("mass_cancel_prediction_orders"))
@safe_tool
async def mass_cancel_prediction_orders(
    account_id: str,
    symbol: Optional[str] = None,
    outcome: Optional[str] = None,
    output_type: int = 0,
) -> Dict[str, Any]:
    """Request cancellation of working orders for the account, a symbol, or one outcome.

    Args:
        account_id: Account to cancel on (required).
        symbol: Limit the cancel to this contract symbol; omit for every working order.
        outcome: YES or NO; requires symbol.
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    viz_json = await mass_cancel_prediction_orders_impl(account_id, symbol=symbol, outcome=outcome)
    return _output(viz_json, output_type)
