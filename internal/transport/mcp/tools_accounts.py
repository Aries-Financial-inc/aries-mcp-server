"""Accounts Tools for Finance.dev API.

This module contains account-related tools including user accounts,
positions, and balances.
"""

from typing import Any, Dict, Optional

from internal.infra.observability import get_logger
from internal.transport.mcp.formatters.accounts import (
    format_user_accounts,
    format_account_positions,
    format_account_balances,
    format_account_orders,
)
from internal.transport.mcp.output_formats import format_output
from .filters import apply_filters
from .filter_utils.accounts import (
    apply_order_filters,
    filter_by_is_sim,
    filter_position_value,
    filter_positions_by_side,
)
from .pagination import fetch_all_pages, mcp_paginate, truncation_note
from .tools_common import api_request
from .server import mcp
from .tool_description_registry import tool_options
from .tools_error_handler import safe_tool

logger = get_logger(__name__)


@mcp.tool(**tool_options("get_user_accounts"))
@safe_tool
async def get_user_accounts(
    status: Optional[str] = None,
    is_sim: Optional[bool] = None,
    output_type: int = 0,
) -> Dict[str, Any]:
    """
    Args:
        status: Filter by account status (CSV).
        is_sim: Filter by sim/live flag.
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    response = await api_request("GET", "/v2/users/me/accounts")
    response.raise_for_status()
    data = response.json()

    accounts = data.get("accounts", [])
    accounts = apply_filters(accounts, status=status)
    accounts = filter_by_is_sim(accounts, is_sim)
    return format_output(format_user_accounts(accounts), output_type)


@mcp.tool(**tool_options("get_account_positions"))
@safe_tool
async def get_account_positions(
    account_id: str,
    side: Optional[str] = None,
    symbol_contains: Optional[str] = None,
    min_value: Optional[float] = None,
    max_value: Optional[float] = None,
    sort_by: Optional[str] = None,
    sort_order: Optional[str] = None,
    output_type: int = 0,
) -> Dict[str, Any]:
    """
    Args:
        account_id: The account ID to get positions for (required)
        side: LONG or SHORT (derived from quantity sign).
        symbol_contains: Case-insensitive substring match on symbol.
        min_value: Lower bound on marketValue (USD).
        max_value: Upper bound on marketValue (USD).
        sort_by: Field name to sort by.
        sort_order: ``asc`` or ``desc``.
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    positions = await _get_account_positions_impl(account_id)

    # Zero-quantity rows are closed positions: hide them and say how many were hidden.
    hidden = sum(1 for p in positions if _qty_is_zero(p))
    positions = [p for p in positions if not _qty_is_zero(p)]

    positions = filter_positions_by_side(positions, side)
    positions = filter_position_value(
        positions,
        symbol_contains=symbol_contains,
        min_value=min_value,
        max_value=max_value,
        sort_by=sort_by,
        sort_order=sort_order,
    )

    result = format_account_positions(positions, account_id)
    if hidden:
        result["table"]["title"] += f" — {hidden} zero-quantity row(s) hidden"
    return format_output(result, output_type)


async def _get_account_positions_impl(account_id: str) -> list:
    """Fetch raw positions for an account (all pages, singleton recovered)."""
    fetched = await fetch_all_pages(
        path=f"/v1/accounts/{account_id}/positions",
        base_params={},
        list_keys=("positions", "data"),
    )
    positions = list(fetched.rows)

    # Singleton payload: the backend sometimes returns ``{"positions": {...}}``
    # for an account holding exactly one position. ``extract_list`` only
    # produces list-shaped rows, so recover the dict and promote it to a
    # one-item list.
    if not positions and isinstance(fetched.raw_first_page, dict):
        for key in ("positions", "data"):
            v = fetched.raw_first_page.get(key)
            if isinstance(v, dict):
                positions = [v]
                break
    return positions


def _qty_is_zero(position: Any) -> bool:
    """True for a position whose quantity is exactly zero."""
    try:
        return isinstance(position, dict) and float(position.get("quantity")) == 0
    except (TypeError, ValueError):
        return False


@mcp.tool(**tool_options("get_account_balances"))
@safe_tool
async def get_account_balances(account_id: str, output_type: int = 0) -> Dict[str, Any]:
    """
    Args:
        account_id: The account ID to get balances for (required)
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    response = await api_request("GET", f"/v1/accounts/{account_id}/balances")
    response.raise_for_status()
    data = response.json()
    return format_output(format_account_balances(data, account_id), output_type)


def _normalize_rfc3339(s: str, end_of_day: bool = False) -> str:
    """Accept ``YYYY-MM-DD`` or RFC3339; return RFC3339-Z.

    Date-only inputs are anchored to the day's bounds in UTC so the inclusive
    range covers the whole day:
      - ``end_of_day=False`` → ``YYYY-MM-DDT00:00:00Z`` (start of day, for ``from``)
      - ``end_of_day=True``  → ``YYYY-MM-DDT23:59:59Z`` (end of day, for ``to``)

    Anything that's already a full timestamp is passed through unchanged — the
    Trade Service returns 400 for malformed timestamps.
    """
    if isinstance(s, str) and len(s) == 10 and s[4] == "-" and s[7] == "-":
        suffix = "T23:59:59Z" if end_of_day else "T00:00:00Z"
        return f"{s}{suffix}"
    return s


def _build_orders_v2_params(**extra: Any) -> Dict[str, Any]:
    """Drop None values — query params we don't want to send."""
    return {k: v for k, v in extra.items() if v is not None}


@mcp.tool(**tool_options("get_account_orders"))
@safe_tool
async def get_account_orders(
    account_id: str,
    cursor: Optional[str] = None,
    limit: Optional[int] = None,
    status: Optional[str] = None,
    side: Optional[str] = None,
    order_type: Optional[str] = None,
    symbol_contains: Optional[str] = None,
    output_type: int = 0,
) -> Dict[str, Any]:
    """Get active orders (open + today's terminal activity) for the given account.

    The handler fetches every backend page, applies filters against the
    complete dataset, then paginates the filtered list back via an opaque MCP
    cursor. Filtering is never partial: ``limit`` bounds the filtered result,
    not the fetch, so a busy account cannot push working orders out of the
    page (F-051).

    Args:
        account_id: The account ID to get orders for (required).
        cursor: Opaque MCP cursor from a previous response's ``next_page``.
        limit: MCP page size for the LLM-facing response (default 50, max 500).
        status: CSV order states (NEW, OPEN, PARTIALLY_FILLED, FILLED, REPLACED,
            CANCELED, REJECTED, EXPIRED). "OPEN" is a group covering everything
            still working (NEW, PENDING_NEW, OPEN, PARTIALLY_FILLED, REPLACED).
        side: BUY or SELL.
        order_type: CSV (MARKET, LIMIT, STOP, STOP_LIMIT).
        symbol_contains: Case-insensitive substring match on the ticker.
        output_type: 0=markdown (default), 1=viz-json, 2=chart data.
    """
    fetched = await fetch_all_pages(
        path=f"/v2/accounts/{account_id}/orders",
        base_params={},
        list_keys=("orders", "data"),
    )

    filtered = apply_order_filters(
        fetched.rows,
        status=status,
        side=side,
        order_type=order_type,
        symbol_contains=symbol_contains,
    )
    page, next_cursor, total = mcp_paginate(filtered, cursor=cursor, limit=limit)

    payload: Dict[str, Any] = {"orders": page, "nextCursor": next_cursor, "total": total}
    if fetched.truncated:
        payload["truncated"] = True
        payload["truncationNote"] = truncation_note(pages_walked=fetched.pages_walked)

    return format_output(format_account_orders(payload, account_id), output_type)


@mcp.tool(**tool_options("get_account_orders_history"))
@safe_tool
async def get_account_orders_history(
    account_id: str,
    from_date: str,
    to_date: Optional[str] = None,
    order_by: Optional[str] = None,
    exclude_today: Optional[bool] = None,
    cursor: Optional[int] = None,
    limit: Optional[int] = None,
    status: Optional[str] = None,
    side: Optional[str] = None,
    order_type: Optional[str] = None,
    symbol_contains: Optional[str] = None,
    min_value: Optional[float] = None,
    max_value: Optional[float] = None,
    output_type: int = 0,
) -> Dict[str, Any]:
    """Get historical orders (DB-only, date-range) for the given account.

    Args:
        account_id: The account ID (required).
        from_date: Inclusive lower bound (``YYYY-MM-DD`` or RFC3339), required.
        to_date: Inclusive upper bound.
        order_by: ``asc`` or ``desc`` (default ``desc``).
        exclude_today: When true, omits today's activity.
        cursor: Opaque pagination cursor.
        limit: Page size.
        status: CSV order states (FILLED, CANCELED, REJECTED, EXPIRED, PARTIALLY_FILLED).
        side: BUY or SELL.
        order_type: CSV (MARKET, LIMIT, STOP, STOP_LIMIT).
        symbol_contains: Case-insensitive substring match on the ticker.
        min_value: Lower bound on order notional (USD).
        max_value: Upper bound on order notional (USD).
        output_type: 0=markdown (default), 1=viz-json, 2=chart data.
    """
    params = _build_orders_v2_params(**{
        "from": _normalize_rfc3339(from_date),
        "to": _normalize_rfc3339(to_date, end_of_day=True) if to_date else None,
        "order_by": order_by,
        "exclude_today": exclude_today,
        "cursor": cursor,
        "limit": limit,
    })
    response = await api_request(
        "GET", f"/v2/accounts/{account_id}/orders/history", params=params,
    )
    response.raise_for_status()
    data = response.json()

    orders = data.get("orders", []) if isinstance(data, dict) else (data or [])
    filtered = apply_order_filters(
        orders,
        status=status,
        side=side,
        order_type=order_type,
        symbol_contains=symbol_contains,
        min_value=min_value,
        max_value=max_value,
    )
    if isinstance(data, dict):
        data = {**data, "orders": filtered}
    else:
        data = filtered

    return format_output(format_account_orders(data, account_id), output_type)
