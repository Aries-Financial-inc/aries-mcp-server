"""Viz-JSON formatters for order-related tools.

This module provides formatters for order operations, quotes, symbol information,
and historical bars data.
"""

from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Any, Dict, List, Literal, Optional

from internal.transport.mcp.formatters._format_helpers import (
    US_EASTERN,
    _decimal_or_none,
    _filled_quantity,
    _fmt_dollar,
    _fmt_int,
    _fmt_pct,
    _format_cell_value,
    _has_execution,
)
from internal.transport.mcp.formatters.chart_hints import (
    DataCategory,
    with_chart_hints,
)
from internal.transport.mcp.symbols import normalize_occ_symbol


def _fmt_order_qty(value: Any) -> str:
    """Keep fractional shares/contracts exact, including quantities above float precision."""
    if value is None or value == "":
        return ""
    try:
        quantity = Decimal(str(value))
        return format(quantity, ",f") if quantity.is_finite() else ""
    except InvalidOperation:
        return ""


def _fmt_order_legs(legs: Any, symbol: Any) -> str:
    """Render leg identifiers and ratios in a single table cell."""
    if not isinstance(legs, list):
        return _format_cell_value(legs)
    labels = (
        ("symbol", "Symbol"), ("side", "Side"), ("ratioQty", "Ratio"),
        ("securityType", "Security Type"), ("positionEffect", "Position Effect"),
        ("putCall", "Put/Call"), ("strikePrice", "Strike Price"),
        ("maturity", "Expiry"), ("cfiCode", "CFI Code"),
    )
    rendered = []
    for index, leg in enumerate(legs, start=1):
        if not isinstance(leg, dict):
            rendered.append(f"Leg {index}: {_format_cell_value(leg)}")
            continue
        fields = {**leg, "symbol": leg.get("symbol") or symbol}
        details = ", ".join(
            f"{label}: {_format_cell_value(fields[key])}"
            for key, label in labels if fields.get(key) not in (None, "")
        )
        rendered.append(f"Leg {index}: {details}")
    return "; ".join(rendered)


def format_order_result(
    data: Dict[str, Any],
    table_title: Optional[str] = None,
    *,
    request_data: Optional[Dict[str, Any]] = None,
    operation: Optional[Literal["preview", "place", "replace", "cancel"]] = None,
) -> Dict[str, Any]:
    """
    Format order operation result (place, update, cancel, preview) to viz-json.

    Preserve each operation's columns, then append missing display context.
    Backend values take precedence over normalized request fields. Request
    context never supplies execution status, fills, or other backend outcomes.

    Args:
        data: Order response data
        table_title: Legacy custom title, used only when operation is omitted.
        request_data: Normalized order payload, used only for missing display fields.
        operation: Determines the generated title and response columns. Response-key
            detection is the legacy fallback when omitted.

    Returns:
        Dict with 'table' and 'chartHints' (None for key-value data)
    """
    if operation is not None:
        label = {
            "preview": "Order Preview",
            "place": "Place Order",
            "replace": "Update Order",
            "cancel": "Cancel Order",
        }[operation]
        symbol = data.get("symbol") if isinstance(data, dict) else None
        if not isinstance(symbol, str) or not symbol.strip():
            symbol = (request_data or {}).get("symbol")
        symbol = normalize_occ_symbol(symbol).upper() if isinstance(symbol, str) else ""
        table_title = f"{label} — {symbol}" if symbol else label

    if data is None or not isinstance(data, dict) or len(data) == 0:
        table = {
            "type": "table",
            "title": table_title or "Order Result",
            "data": {
                "headers": ["Message"],
                "rows": [["No data available"]]
            }
        }
        return with_chart_hints(table, DataCategory.KEY_VALUE)

    # Whitelist context: never include account/client IDs or invent backend outcomes.
    context_fields = (
        "symbol", "side", "qty", "type", "price", "stopPrice", "timeInForce",
        "currency", "legs", "origClOrdId", "securityType", "putCall",
        "strikePrice", "maturity",
    )
    data = dict(data)
    request_data = request_data or {}
    # Replace/cancel send qty "0" when the order size is not echoed; no order has zero size.
    order_qty = _decimal_or_none(data.get("qty"))
    if operation in ("replace", "cancel") and order_qty is not None and order_qty <= 0:
        data["qty"] = None
    for key in context_fields:
        if data.get(key) in (None, "") and request_data.get(key) not in (None, ""):
            data[key] = request_data[key]

    # Detect operation type from response keys and use appropriate static headers
    if operation == "preview" or (
        operation is None and ("estimatedCost" in data or "estimatedMargin" in data)
    ):
        # Preview order response
        headers = ["Estimated Cost", "Estimated Margin", "Commission",
                    "Buying Power Impact", "Fees", "Option Fees",
                    "Option Requirement", "Option Premium"]
        row = [
            _fmt_dollar(data.get("estimatedCost")),
            _fmt_dollar(data.get("estimatedMargin")),
            _fmt_dollar(data.get("commission")),
            _fmt_dollar(data.get("buyingPowerImpact")),
            _fmt_dollar(data.get("fees")),
            _fmt_dollar(data.get("optionFees")),
            _fmt_dollar(data.get("optionRequirement")),
            _fmt_dollar(data.get("optionPremium")),
        ]
    elif operation in ("replace", "cancel") or (operation is None and "origClOrdId" in data):
        # Update or cancel response
        headers = ["Status", "Order ID", "Original Order ID", "Qty",
                    "Price", "Text", "Transact Time"]
        row = [
            _format_cell_value(data.get("status")),
            _format_cell_value(data.get("clOrdId")),
            _format_cell_value(data.get("origClOrdId")),
            _fmt_order_qty(data.get("qty")),
            _fmt_dollar(data.get("price")),
            _format_cell_value(data.get("text")),
            _format_cell_value(data.get("transactTime")),
        ]
    else:
        # Place order response
        filled_qty = _filled_quantity(data.get("cumQty"), data.get("qty"), data.get("leavesQty"))
        avg_price = data.get("avgPrice")
        headers = ["Status", "Order ID", "Symbol", "Side", "Qty",
                    "Filled Qty", "Avg Price", "Text", "Transact Time"]
        row = [
            _format_cell_value(data.get("status")),
            _format_cell_value(data.get("clOrdId")),
            _format_cell_value(data.get("symbol")),
            _format_cell_value(data.get("side")),
            _fmt_order_qty(data.get("qty")),
            _fmt_order_qty(filled_qty),
            _fmt_dollar(avg_price) if _has_execution(filled_qty, avg_price) else "",
            _format_cell_value(data.get("text")),
            _format_cell_value(data.get("transactTime")),
        ]

    # Keep existing columns in place; use the same context labels for every operation.
    for key, label, formatter in (
        ("symbol", "Symbol", _format_cell_value),
        ("side", "Side", _format_cell_value),
        ("qty", "Qty", _fmt_order_qty),
        ("type", "Order Type", _format_cell_value),
        ("price", "Price", _fmt_dollar),
        ("stopPrice", "Stop Price", _fmt_dollar),
        ("timeInForce", "Time in Force", _format_cell_value),
        ("currency", "Currency", _format_cell_value),
    ):
        if label not in headers:
            headers.append(label)
            row.append(formatter(data.get(key)))

    # Only show optional contract details and diagnostics when they are reported.
    for key, label, formatter in (
        ("securityType", "Security Type", _format_cell_value),
        ("putCall", "Put/Call", _format_cell_value),
        ("strikePrice", "Strike Price", _fmt_dollar),
        ("maturity", "Expiry", _format_cell_value),
        ("errors", "Errors", _format_cell_value),
        ("warnings", "Warnings", _format_cell_value),
        ("warnRuleId", "Warning Rule ID", _format_cell_value),
        ("numDayTrades", "Day Trades", _fmt_int),
    ):
        if data.get(key) not in (None, "", [], {}):
            headers.append(label)
            row.append(formatter(data[key]))
    if data.get("legs"):
        headers.append("Legs")
        row.append(_fmt_order_legs(data["legs"], data.get("symbol")))

    table = {
        "type": "table",
        "title": table_title or "Order Result",
        "data": {
            "headers": headers,
            "rows": [row]
        }
    }

    return with_chart_hints(table, DataCategory.KEY_VALUE)


def format_quotes(data: Dict[str, Any]) -> Dict[str, Any]:
    """
    Format quote response to viz-json table format with chart hints.
    
    Quotes are comparison data - can be visualized as bar charts comparing prices.
    
    Args:
        data: Quote API response with structure:
              {"s": "ok", "d": [{"s": "AAPL", "n": "Apple Inc", "v": {...quote values...}}]}
    
    Returns:
        Dict with 'table' and 'chartHints' for comparison charts
    """
    if data is None or not isinstance(data, dict):
        table = {
            "type": "table",
            "title": "Quotes",
            "data": {
                "headers": ["Message"],
                "rows": [["No quote data available"]]
            }
        }
        return with_chart_hints(table, DataCategory.KEY_VALUE)
    
    if data.get("s") != "ok":
        table = {
            "type": "table",
            "title": "Quotes",
            "data": {
                "headers": ["Error"],
                "rows": [[data.get("s", "Unknown error")]]
            }
        }
        return with_chart_hints(table, DataCategory.KEY_VALUE)
    
    quotes = data.get("d", [])
    if not quotes:
        table = {
            "type": "table",
            "title": "Quotes",
            "data": {
                "headers": ["Message"],
                "rows": [["No quotes found"]]
            }
        }
        return with_chart_hints(table, DataCategory.KEY_VALUE)
    
    headers = [
        "Symbol", "Name", "Last Price", "Change", "Change %",
        "Bid", "Ask", "Open", "High", "Low", "Prev Close",
        "Volume", "Exchange"
    ]
    
    rows = []
    for quote in quotes:
        symbol = quote.get("s", "")
        name = quote.get("n", "")
        v = quote.get("v", {})
        
        row = [
            symbol,
            name,
            _fmt_dollar(v.get("lp")),
            _fmt_dollar(v.get("ch")),
            _fmt_pct(v.get("chp")),
            _fmt_dollar(v.get("bid")),
            _fmt_dollar(v.get("ask")),
            _fmt_dollar(v.get("open_price")),
            _fmt_dollar(v.get("high_price")),
            _fmt_dollar(v.get("low_price")),
            _fmt_dollar(v.get("prev_close_price")),
            _fmt_int(v.get("volume")),
            str(v.get("exchange", ""))
        ]
        rows.append(row)
    
    table = {
        "type": "table",
        "title": f"Quotes ({len(rows)})",
        "data": {
            "headers": headers,
            "rows": rows
        }
    }
    
    # Quotes can be compared using bar charts
    return with_chart_hints(table, DataCategory.COMPARISON, recommended="bar")


def format_symbol_info(data: Dict[str, Any]) -> Dict[str, Any]:
    """
    Format symbol information response to viz-json table format.
    
    Symbol info is key-value data with no chart compatibility.
    
    Args:
        data: Symbol information response
    
    Returns:
        Dict with 'table' and 'chartHints' (None for key-value data)
    """
    if data is None or not isinstance(data, dict) or len(data) == 0:
        table = {
            "type": "table",
            "title": "Symbol Information",
            "data": {
                "headers": ["Message"],
                "rows": [["No symbol information available"]]
            }
        }
        return with_chart_hints(table, DataCategory.KEY_VALUE)
    
    symbol = data.get("ticker") or data.get("symbol") or "Unknown"
    
    headers = []
    row = []
    
    for key, value in data.items():
        headers.append(key)
        
        if value is None:
            row.append("")
        elif isinstance(value, bool):
            row.append("Yes" if value else "No")
        elif isinstance(value, list):
            row.append(", ".join(str(item) for item in value))
        else:
            row.append(str(value))
    
    table = {
        "type": "table",
        "title": f"Symbol Information ({symbol})",
        "data": {
            "headers": headers,
            "rows": [row]
        }
    }
    
    return with_chart_hints(table, DataCategory.KEY_VALUE)


def format_historical_bars(data: Dict[str, Any], symbol: str, resolution: str, chart_type: str = "candlestick") -> Dict[str, Any]:
    """
    Format historical bars API response to viz-json chart format.

    Returns chart data directly to save tokens and avoid table-to-chart conversion.

    Args:
        data: API response with structure:
              {"s": "ok", "t": [...], "o": [...], "h": [...], "l": [...], "c": [...], "v": [...]}
        symbol: Trading symbol (e.g., AAPL)
        resolution: Time resolution (e.g., "D", "60", "15")
        chart_type: Chart visualization type (default: "candlestick")

    Returns:
        Dict with chart viz-json format
    """
    # Determine resolution label and time format for title
    if resolution.upper() in ["D", "W", "M"]:
        time_format = "%Y-%m-%d"
        resolution_label = {"D": "Daily", "W": "Weekly", "M": "Monthly"}.get(
            resolution.upper(), resolution
        )
    else:
        time_format = "%Y-%m-%d %H:%M"
        resolution_label = f"{resolution}min"
    
    # Handle error cases - return error table
    if data is None or not isinstance(data, dict):
        return {
            "type": "table",
            "title": f"{symbol} - Historical Bars ({resolution_label})",
            "data": {
                "headers": ["Message"],
                "rows": [["No data available"]]
            }
        }
    
    status = data.get("s", "")
    if status != "ok":
        return {
            "type": "table",
            "title": f"{symbol} - Historical Bars ({resolution_label})",
            "data": {
                "headers": ["Error"],
                "rows": [[status if status else "Unknown error"]]
            }
        }
    
    timestamps = data.get("t", [])
    opens = data.get("o", [])
    highs = data.get("h", [])
    lows = data.get("l", [])
    closes = data.get("c", [])
    volumes = data.get("v", [])
    
    if not timestamps:
        return {
            "type": "table",
            "title": f"{symbol} - Historical Bars ({resolution_label})",
            "data": {
                "headers": ["Message"],
                "rows": [["No bar data in response"]]
            }
        }
    
    # Build candlestick chart data directly
    chart_data: List[Dict[str, Any]] = []
    num_bars = len(timestamps)
    
    for i in range(num_bars):
        try:
            ts = timestamps[i]
            # Render in US Eastern: intraday bars get ET wall time; daily bars
            # are anchored at midnight ET (05:00/04:00 UTC) so the date is unchanged.
            time_str = datetime.fromtimestamp(ts, tz=US_EASTERN).strftime(time_format)
            
            bar: Dict[str, Any] = {"time": time_str}
            
            if i < len(opens) and opens[i] is not None:
                bar["open"] = opens[i]
            if i < len(highs) and highs[i] is not None:
                bar["high"] = highs[i]
            if i < len(lows) and lows[i] is not None:
                bar["low"] = lows[i]
            if i < len(closes) and closes[i] is not None:
                bar["close"] = closes[i]
            if volumes and i < len(volumes) and volumes[i] is not None:
                bar["volume"] = volumes[i]
            
            chart_data.append(bar)
        except (ValueError, TypeError, OSError):
            continue
    
    # Generate title with date range if available
    if chart_data:
        first_date = chart_data[0].get("time", "")
        last_date = chart_data[-1].get("time", "")
        title = f"{symbol} - Price Action ({first_date} - {last_date})"
    else:
        title = f"{symbol} - Historical Bars ({resolution_label})"
    
    return {
        "stock": symbol,
        "type": chart_type,
        "title": title,
        "data": chart_data
    }
