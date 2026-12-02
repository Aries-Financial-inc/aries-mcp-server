"""Viz-JSON formatters for account-related tools.

This module provides formatters for account positions, balances, and user accounts.
"""

import json
from datetime import datetime, timezone
from typing import Any, Dict, List

from internal.transport.mcp.filter_utils.accounts import contract_multiplier
from internal.transport.mcp.formatters._format_helpers import (
    US_EASTERN, _filled_quantity, _fmt_date, _fmt_datetime_et, _fmt_dollar, _has_execution,
)
from internal.transport.mcp.formatters.chart_hints import (
    DataCategory,
    with_chart_hints,
)


def format_user_accounts(accounts: List[Dict[str, Any]]) -> Dict[str, Any]:
    """
    Format user accounts list to viz-json table format.

    User accounts are key-value data with no chart compatibility.
    Dynamically extracts headers from the API response so the formatter
    stays in sync regardless of upstream schema changes.

    Args:
        accounts: List of account dictionaries

    Returns:
        Dict with 'table' and 'chartHints' (None for key-value data)
    """
    if not accounts:
        table = {
            "type": "table",
            "title": "User Accounts",
            "data": {
                "headers": ["Message"],
                "rows": [["No accounts found"]]
            }
        }
        return with_chart_hints(table, DataCategory.KEY_VALUE)

    if isinstance(accounts[0], dict):
        all_keys: List[str] = []
        seen: set = set()
        for account in accounts:
            for k in account.keys():
                if k not in seen:
                    seen.add(k)
                    all_keys.append(k)
        headers = all_keys
        rows = []
        for account in accounts:
            row = []
            for header in headers:
                value = account.get(header, "")
                if header in {"created_at", "updated_at"}:
                    row.append(_fmt_datetime_et(value))
                elif value is None:
                    row.append("")
                elif isinstance(value, bool):
                    row.append("Yes" if value else "No")
                elif isinstance(value, (list, dict)):
                    try:
                        row.append(json.dumps(value))
                    except (TypeError, ValueError):
                        row.append(str(value))
                else:
                    row.append(str(value))
            rows.append(row)
    else:
        headers = ["Account"]
        rows = [[str(a)] for a in accounts]

    table = {
        "type": "table",
        "title": f"User Accounts ({len(accounts)})",
        "data": {
            "headers": headers,
            "rows": rows
        }
    }

    return with_chart_hints(table, DataCategory.KEY_VALUE)


def _format_currency(value: Any) -> str:
    """Format a value as currency ($X,XXX.XX). Returns '$0.00' for zero/empty,
    and '-$X,XXX.XX' for negatives."""
    if value in ("", None, 0, "0", 0.0, "0.0", "0.00"):
        return "$0.00"
    try:
        num = float(value)
        if num < 0:
            return f"-${abs(num):,.2f}"
        return f"${num:,.2f}"
    except (ValueError, TypeError):
        return str(value)


def _format_currency_or_empty(value: Any) -> str:
    """Format as currency, but return empty string for zero/missing
    (used for Limit/Stop columns)."""
    if value in ("", None, 0, "0", 0.0, "0.0", "0.00"):
        return ""
    try:
        num = float(value)
        if num < 0:
            return f"-${abs(num):,.2f}"
        return f"${num:,.2f}"
    except (ValueError, TypeError):
        return str(value)


def format_account_positions(data: Any, account_id: str) -> Dict[str, Any]:
    """
    Format account positions to viz-json table format.

    Positions can be visualized as pie/donut charts showing portfolio allocation.

    Args:
        data: Positions response data (list or dict with positions)
        account_id: The account ID

    Returns:
        Dict with 'table' and 'chartHints' for distribution charts
    """
    # Extract positions list from various response formats
    positions = []
    if isinstance(data, list):
        positions = data
    elif isinstance(data, dict):
        positions = data.get("positions", data.get("data", []))
        if isinstance(positions, dict):
            positions = [positions]

    if not positions:
        table = {
            "type": "table",
            "title": f"Account Positions ({account_id})",
            "data": {
                "headers": ["Message"],
                "rows": [["No positions found"]]
            }
        }
        return with_chart_hints(table, DataCategory.KEY_VALUE)

    headers = ["Symbol", "Instrument", "Quantity", "Avg Price",
               "Realized P&L", "Unrealized P&L", "Daily P&L",
               "Value Bought", "Value Sold", "Market Value"]

    rows = []
    for p in positions:
        if not isinstance(p, dict):
            continue
        rows.append([
            str(p.get("symbol", "")),
            str(p.get("instrument", "")),
            str(p.get("quantity", "")),
            _format_currency(p.get("averagePrice", "")),
            _format_currency(p.get("realizedPl", "")),
            _format_currency(p.get("unrealizedPl", "")),
            _format_currency(p.get("dailyPl", "")),
            _format_currency(p.get("valueBought", "")),
            _format_currency(p.get("valueSold", "")),
            _format_currency(p.get("marketValue", "")),
        ])

    table = {
        "type": "table",
        "title": f"Account Positions ({account_id})",
        "data": {"headers": headers, "rows": rows}
    }

    # Positions can be shown as pie chart for allocation
    return with_chart_hints(table, DataCategory.DISTRIBUTION, recommended="pie")


_BALANCE_FIELDS = [
    ("totalEquity", "Total Equity"),
    ("startOfDayCash", "Start of Day Cash"),
    ("settledFunds", "Settled Funds"),
    ("unsettledFunds", "Unsettled Funds"),
    ("heldBackFunds", "Held Back Funds"),
    ("netBuyingPower", "Net Buying Power"),
    ("stockBuyingPower", "Stock Buying Power"),
    ("optionBuyingPower", "Option Buying Power"),
    ("dayTradeBuyingPower", "Day Trade Buying Power"),
    ("dayTradeOvernightRegTBuyingPower", "Day Trade Overnight Reg-T Buying Power"),
    ("realizedPl", "Realized P&L"),
    ("unrealizedPl", "Unrealized P&L"),
    ("credit", "Credit"),
    ("creditRemaining", "Credit Remaining"),
    ("maintReq", "Maintenance Requirement"),
    ("grossMargin", "Gross Margin"),
    ("sma", "SMA"),
    ("valueBought", "Value Bought"),
    ("valueSold", "Value Sold"),
    ("pendingOrdersCount", "Pending Orders"),
    ("pendingOrdersMarginRequirements", "Pending Orders Margin Req."),
    ("pdt", "PDT"),
    ("pdtCreditRemaining", "PDT Credit Remaining"),
    ("sodTtlEquity", "SOD Total Equity"),
    ("sodPositionsMarketValue", "SOD Positions Market Value"),
    ("sodTtlEquityUpdatedAt", "SOD Equity Updated At"),
]

_NON_CURRENCY_FIELDS = {"pendingOrdersCount", "sodTtlEquityUpdatedAt"}


def _fmt_balance_value(key: str, raw: Any) -> str:
    if raw is None or raw == "":
        return "—"
    if key in _NON_CURRENCY_FIELDS:
        return str(raw)
    try:
        num = float(raw)
        if num < 0:
            return f"-${abs(num):,.2f}"
        return f"${num:,.2f}"
    except (ValueError, TypeError):
        return str(raw)


def format_account_balances(data: Any, account_id: str) -> Dict[str, Any]:
    """
    Format account balances to viz-json table format.

    Balances are key-value metrics with no chart compatibility. Renders curated
    fields with currency formatting; falls back to raw key/value pairs if no
    known fields match.

    Args:
        data: Balances response data
        account_id: The account ID

    Returns:
        Dict with 'table' and 'chartHints' (None for key-value data)
    """
    if data is None or (isinstance(data, dict) and len(data) == 0):
        table = {
            "type": "table",
            "title": f"Account Balances ({account_id})",
            "data": {
                "headers": ["Message"],
                "rows": [["No balance data available"]]
            }
        }
        return with_chart_hints(table, DataCategory.KEY_VALUE)

    if isinstance(data, dict):
        rows: List[List[str]] = []
        for key, label in _BALANCE_FIELDS:
            if key in data:
                rows.append([label, _fmt_balance_value(key, data[key])])

        if not rows:
            for key, value in data.items():
                if value is None:
                    rendered = ""
                elif isinstance(value, bool):
                    rendered = "Yes" if value else "No"
                elif isinstance(value, (list, dict)):
                    try:
                        rendered = json.dumps(value)
                    except (TypeError, ValueError):
                        rendered = str(value)
                else:
                    rendered = str(value)
                rows.append([key, rendered])

        table = {
            "type": "table",
            "title": f"Account Balances ({account_id})",
            "data": {
                "headers": ["Field", "Value"],
                "rows": rows,
            }
        }
    else:
        table = {
            "type": "table",
            "title": f"Account Balances ({account_id})",
            "data": {
                "headers": ["Field", "Value"],
                "rows": [["Balance", str(data)]],
            }
        }

    return with_chart_hints(table, DataCategory.KEY_VALUE)


def _format_status(raw: str) -> str:
    """Format status to match frontend StatusCell: lowercase, underscores to spaces, capitalize."""
    if not raw:
        return ""
    return raw.lower().replace("_", " ").title()


def _format_order_date(raw: str) -> str:
    """Format ISO date to match frontend DateCell: 'MMM DD hh:mm:ss', in US Eastern."""
    if not raw:
        return ""
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(US_EASTERN).strftime("%b %d %I:%M:%S")
    except (ValueError, TypeError):
        return raw


def _format_quantity(quantity: Any, side: str) -> str:
    """Format quantity to match frontend QuantityCell: negative for SELL orders."""
    if quantity in ("", None):
        return ""
    try:
        val = int(quantity)
        if side.upper() == "SELL":
            val = -abs(val)
        return str(val)
    except (ValueError, TypeError):
        return str(quantity)


def _format_option_symbol(
    symbol: str, maturity: str, strike_price: Any, put_call: str, omit_symbol: bool = False,
) -> str:
    """Format an option symbol to match the frontend Order History widget.

    Frontend format: MM/DD/YY $STRIKE PUT/CALL
    With symbol:     GOOG 04/10/26 $180.00 PUT
    Without symbol:  04/10/26 $180.00 PUT
    """
    # Convert maturity from YYYY-MM-DD to MM/DD/YY
    date_part = ""
    if maturity:
        parts = str(maturity).split("-")
        if len(parts) == 3:
            date_part = f"{parts[1]}/{parts[2]}/{parts[0][2:]}"

    # Format strike price as currency ($180.00)
    strike_part = ""
    if strike_price not in ("", None):
        try:
            strike_part = f"${float(strike_price):,.2f}"
        except (ValueError, TypeError):
            strike_part = f"${strike_price}"

    pc_part = str(put_call).upper() if put_call else ""

    formatted = f"{date_part} {strike_part} {pc_part}".strip()
    if omit_symbol or not symbol:
        return formatted
    return f"{symbol} {formatted}".strip()


def _derive_total_cost(price: Any, qty: Any, avg_price: Any, cum_qty: Any, multiplier: float = 1.0) -> str:
    """Derive Total Cost/Credit for v2 orders (no totalCost field).

    Prefer actual filled cost (avgPrice * cumQty); fall back to limit notional
    (price * qty); else empty so MARKET / unfilled orders don't render $0.00.
    ``multiplier`` is the per-contract deliverable size (100 for standard
    options, 1 for equities) — prices are per share, quantities per contract.
    """
    try:
        ap = float(avg_price) if avg_price not in ("", None) else 0.0
        cq = float(cum_qty) if cum_qty not in ("", None) else 0.0
        if ap > 0 and cq > 0:
            return _format_currency(ap * cq * multiplier)
    except (ValueError, TypeError):
        pass
    try:
        p = float(price) if price not in ("", None) else 0.0
        q = float(qty) if qty not in ("", None) else 0.0
        if p > 0 and q > 0:
            return _format_currency(p * q * multiplier)
    except (ValueError, TypeError):
        pass
    return ""


def _leg_avg_price(leg: Dict[str, Any]) -> Any:
    """Read a leg's fill price, tolerating alternative field names."""
    for key in ("avgPrice", "averagePrice", "lastPrice"):
        v = leg.get(key, "")
        if v not in ("", None):
            return v
    return ""


def _calc_avg_fill_price(legs: Any, fallback: Any) -> Any:
    """Mirror the web app's calcAvgFillPrice (OrderStore.ts).

    Order-level ``avgPrice`` is "0" for option orders even when filled; the
    actual fill price lives on each leg. Single leg returns leg.avgPrice;
    multi-leg returns sum(leg.avgPrice * leg.ratioQty). Falls back to the
    order-level value whenever the legs don't carry a non-zero price.
    """
    if not isinstance(legs, list) or not legs:
        return fallback
    if len(legs) == 1:
        leg = legs[0] if isinstance(legs[0], dict) else {}
        leg_avg = _leg_avg_price(leg)
        try:
            if leg_avg not in ("", None) and float(leg_avg) != 0:
                return leg_avg
        except (ValueError, TypeError):
            if leg_avg not in ("", None):
                return leg_avg
        return fallback
    total = 0.0
    any_priced = False
    for leg in legs:
        if not isinstance(leg, dict):
            continue
        try:
            ap = float(_leg_avg_price(leg) or 0)
            ratio = float(leg.get("ratioQty", 1) or 1)
        except (ValueError, TypeError):
            continue
        if ap != 0:
            any_priced = True
        total += ap * ratio
    return total if any_priced else fallback


def _dedupe_orders_by_id(orders: list) -> list:
    """Keep the first entry per ordId so a server-side state-transition
    snapshot never produces two visible rows for the same order. Caller
    pre-sorts by recency."""
    seen: set = set()
    unique: list = []
    for o in orders:
        if not isinstance(o, dict):
            unique.append(o)
            continue
        oid = o.get("ordId")
        if oid is None:
            unique.append(o)
            continue
        if oid in seen:
            continue
        seen.add(oid)
        unique.append(o)
    return unique


def format_account_orders(data: Any, account_id: str) -> Dict[str, Any]:
    """
    Format v2 account orders list to viz-json table format.

    Reads the v2 ``domains/order.Order`` shape from
    ``/v2/accounts/{id}/orders`` and ``/v2/accounts/{id}/orders/history``
    (``qty``/``cumQty``/``ordStatus``/``type``/``timeInForce``).

    Args:
        data: Orders API response (``{"orders": [...], "nextCursor": int}``).
        account_id: The account ID.

    Returns:
        Dict with ``table``, ``chartHints``, and ``next_page`` (cursor for the next
        page, or ``None`` when exhausted).
    """
    orders: list = []
    next_cursor: Any = None
    truncation_note: str = ""
    if isinstance(data, list):
        orders = data
    elif isinstance(data, dict):
        orders = data.get("orders", data.get("data", [])) or []
        next_cursor = data.get("nextCursor")
        if data.get("truncated"):
            truncation_note = str(data.get("truncationNote") or "")

    # Accept either int (legacy backend cursor) or non-empty string
    # (current MCP-issued opaque cursor); anything else means "exhausted".
    if isinstance(next_cursor, int) and next_cursor > 0:
        next_page: Any = next_cursor
    elif isinstance(next_cursor, str) and next_cursor:
        next_page = next_cursor
    else:
        next_page = None

    if not orders:
        table = {
            "type": "table",
            "title": f"Account Orders ({account_id})",
            "data": {
                "headers": ["Message"],
                "rows": [["No orders found"]],
            },
        }
        result = with_chart_hints(table, DataCategory.KEY_VALUE)
        result["next_page"] = next_page
        return result

    # Sort by recency before dedupe so we keep the newest snapshot per ordId.
    # ``updatedAt`` advances on each state transition; ``createdAt`` is fixed.
    orders.sort(
        key=lambda o: (
            (o.get("updatedAt", "") if isinstance(o, dict) else "")
            or (o.get("createdAt", "") if isinstance(o, dict) else ""),
            (o.get("createdAt", "") if isinstance(o, dict) else ""),
        ),
        reverse=True,
    )
    orders = _dedupe_orders_by_id(orders)

    headers = [
        "Symbol", "Status", "Side", "Type", "Time In Force",
        "QTY", "Avg. Fill Price", "QTY Filled",
        "Submitted", "Updated", "Total Cost/Credit", "Limit", "Stop",
    ]
    rows = []
    sub_rows: list = []
    for o in orders:
        if not isinstance(o, dict):
            continue
        legs = o.get("legs", []) or []
        qty = o.get("qty", "")
        filled_qty = _filled_quantity(o.get("cumQty", ""), qty, o.get("leavesQty", ""))
        avg_price = _calc_avg_fill_price(legs, o.get("avgPrice", ""))
        # An unfilled order has no fill price; upstream sends 0 for it.
        avg_fill_price = (
            _format_currency(avg_price) if _has_execution(filled_qty, avg_price) else ""
        )
        price = o.get("price", "")

        # Format symbol to match frontend Order History widget
        symbol = o.get("symbol", "")
        if len(legs) > 1:
            symbol = f"{symbol} MULTI-LEG"
        elif len(legs) == 1 and isinstance(legs[0], dict) and legs[0].get("securityType") == "OPTION":
            leg = legs[0]
            symbol = _format_option_symbol(
                symbol, leg.get("maturity", ""), leg.get("strikePrice", ""), leg.get("putCall", ""),
            )

        side = str(o.get("side", ""))

        rows.append([
            symbol,
            _format_status(str(o.get("ordStatus", ""))),
            side.capitalize(),
            str(o.get("type", "")).capitalize(),
            str(o.get("timeInForce", "")).capitalize(),
            _format_quantity(qty, side),
            avg_fill_price,
            _format_quantity(filled_qty, side),
            _format_order_date(str(o.get("createdAt", ""))),
            _format_order_date(str(o.get("updatedAt", ""))),
            _derive_total_cost(price, qty, avg_price, filled_qty, contract_multiplier(o)),
            _format_currency_or_empty(price),
            _format_currency_or_empty(o.get("stopPrice", "")),
        ])

        # Multi-leg: expandable sub-rows using same columns as parent
        if len(legs) > 1:
            leg_rows = []
            for leg in legs:
                if not isinstance(leg, dict):
                    continue
                ratio = leg.get("ratioQty", "1")
                leg_side = str(leg.get("side", ""))
                try:
                    raw_leg_qty = str(int(ratio) * int(qty)) if qty else ratio
                    raw_leg_filled = str(int(ratio) * int(filled_qty)) if filled_qty else ""
                except (ValueError, TypeError):
                    raw_leg_qty = ratio
                    raw_leg_filled = ""

                leg_symbol = _format_option_symbol(
                    leg.get("symbol", ""),
                    leg.get("maturity", ""),
                    leg.get("strikePrice", ""),
                    leg.get("putCall", ""),
                    omit_symbol=True,
                )

                # Per-leg avgPrice on multi-leg orders (order-level avgPrice is 0)
                leg_avg_price = leg.get("avgPrice", "")

                leg_rows.append([
                    leg_symbol,                                  # Symbol
                    "",                                          # Status
                    leg_side.capitalize(),                        # Side
                    "",                                          # Type
                    "",                                          # Time In Force
                    _format_quantity(raw_leg_qty, leg_side),      # QTY
                    _format_currency(leg_avg_price),              # Avg. Fill Price
                    _format_quantity(raw_leg_filled, leg_side),   # QTY Filled
                    "",                                          # Submitted
                    "",                                          # Updated
                    "",                                          # Total Cost/Credit
                    "",                                          # Limit
                    "",                                          # Stop
                ])
            sub_rows.append({"rows": leg_rows})
        else:
            sub_rows.append(None)

    data_block: Dict[str, Any] = {"headers": headers, "rows": rows}
    if any(s is not None for s in sub_rows):
        data_block["subRows"] = sub_rows
    title = f"Account Orders ({account_id}) — {len(orders)} order(s)"
    if truncation_note:
        # The title is the one field every output converter renders, so the
        # backend-fetch truncation warning rides along with it.
        title = f"{title} · {truncation_note}"
    table = {
        "type": "table",
        "title": title,
        "data": data_block,
    }
    result = with_chart_hints(table, DataCategory.KEY_VALUE)
    result["next_page"] = next_page
    if truncation_note:
        result["truncated"] = True
        result["truncationNote"] = truncation_note
    return result
