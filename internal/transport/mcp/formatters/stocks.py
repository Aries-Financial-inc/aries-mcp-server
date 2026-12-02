"""Viz-json formatters for stocks tools."""

import math
from datetime import datetime
from typing import Any, Dict, List, Optional

from ._format_helpers import US_EASTERN, _fmt_date
from .chart_hints import DataCategory, with_chart_hints


def format_stocks_last_quote(data: Any) -> Dict[str, Any]:
    """
    Format get_stocks_last_quote output as viz-json table.
    
    Args:
        data: API response with quote results
    
    Returns:
        Dict with 'table' and 'chartHints' (KEY_VALUE)
    """
    # Extract results
    results: Dict[str, Any] = {}
    status = ""
    if isinstance(data, dict):
        results = data.get("results", {})
        status = data.get("status", "")
    
    if not results:
        table = {
            "type": "table",
            "title": "Stock Last Quote",
            "data": {
                "headers": ["Message"],
                "rows": [["No quote data available"]]
            }
        }
        return with_chart_hints(table, DataCategory.KEY_VALUE)
    
    ticker = results.get("ticker", "Unknown")
    bid_price = results.get("bidPrice")
    ask_price = results.get("askPrice")
    
    # Calculate spread and midpoint
    spread = ""
    midpoint = ""
    if bid_price and ask_price:
        spread = f"${(ask_price - bid_price):,.2f}"
        midpoint = f"${((bid_price + ask_price) / 2):,.2f}"
    
    rows = [
        ["Ticker", ticker],
        ["Bid Price", f"${bid_price:,.2f}" if bid_price else ""],
        ["Bid Size", f"{results.get('bidSize', 0):,}" if results.get("bidSize") else ""],
        ["Ask Price", f"${ask_price:,.2f}" if ask_price else ""],
        ["Ask Size", f"{results.get('askSize', 0):,}" if results.get("askSize") else ""],
        ["Spread", spread],
        ["Midpoint", midpoint],
        ["Status", status],
    ]
    
    # Filter out empty rows
    rows = [[k, v] for k, v in rows if v]
    
    table = {
        "type": "table",
        "title": f"Stock Last Quote - {ticker}",
        "data": {
            "headers": ["Field", "Value"],
            "rows": rows
        }
    }
    
    # KEY_VALUE data - single quote snapshot
    return with_chart_hints(table, DataCategory.KEY_VALUE)


def _format_stocks_snapshot(results: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Format stocks-type unified snapshot results."""
    headers = [
        "Ticker", "Name", "FMV", "Last Price", "Bid", "Ask", "Spread",
        "Change", "Change %", "Volume", "Prev Close", "Market Status",
    ]

    rows = []
    for item in results:
        if not isinstance(item, dict):
            continue
        last_trade = item.get("lastTrade", {}) or {}
        last_quote = item.get("lastQuote", {}) or {}
        session = item.get("session", {}) or {}

        bid = last_quote.get("bid")
        ask = last_quote.get("ask")
        spread = f"${(ask - bid):,.2f}" if bid and ask else ""

        rows.append([
            item.get("ticker", ""),
            item.get("name", ""),
            f"${item['fmv']:,.2f}" if item.get("fmv") else "",
            f"${last_trade['price']:,.2f}" if last_trade.get("price") else "",
            f"${bid:,.2f}" if bid else "",
            f"${ask:,.2f}" if ask else "",
            spread,
            f"${session['change']:,.2f}" if session.get("change") is not None else "",
            f"{session['changePercent']:.2f}%" if session.get("changePercent") is not None else "",
            f"{session['volume']:,}" if session.get("volume") else "",
            f"${session['previousClose']:,.2f}" if session.get("previousClose") else "",
            item.get("marketStatus", ""),
        ])

    table = {
        "type": "table",
        "title": f"Stocks Unified Snapshot ({len(rows)})",
        "data": {"headers": headers, "rows": rows},
    }
    return with_chart_hints(table, DataCategory.COMPARISON, recommended="bar")


def _format_options_snapshot(results: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Format options-type unified snapshot results."""
    headers = [
        "Contract", "Type", "Strike", "Expiry", "Bid", "Ask", "Midpoint",
        "Last Price", "Break Even", "IV", "Delta", "OI", "Volume",
        "Change %", "Underlying", "Underlying Price",
    ]

    rows = []
    for item in results:
        if not isinstance(item, dict):
            continue
        details = item.get("details", {}) or {}
        greeks = item.get("greeks", {}) or {}
        last_quote = item.get("lastQuote", {}) or {}
        last_trade = item.get("lastTrade", {}) or {}
        session = item.get("session", {}) or {}
        underlying = item.get("underlyingAsset", {}) or {}
        iv = item.get("impliedVolatility")

        rows.append([
            item.get("name", item.get("ticker", "")),
            details.get("contractType", ""),
            f"${details['strikePrice']:,.2f}" if details.get("strikePrice") is not None else "",
            details.get("expirationDate", ""),
            f"${last_quote['bid']:,.2f}" if last_quote.get("bid") is not None else "",
            f"${last_quote['ask']:,.2f}" if last_quote.get("ask") is not None else "",
            f"${last_quote['midpoint']:,.2f}" if last_quote.get("midpoint") is not None else "",
            f"${last_trade['price']:,.2f}" if last_trade.get("price") else "",
            f"${item['breakEvenPrice']:,.2f}" if item.get("breakEvenPrice") is not None else "",
            f"{iv * 100:.2f}%" if iv is not None else "",
            f"{greeks['delta']:.4f}" if greeks.get("delta") is not None else "",
            f"{item['openInterest']:,}" if item.get("openInterest") is not None else "",
            f"{session['volume']:,}" if session.get("volume") else "",
            f"{session['changePercent']:.2f}%" if session.get("changePercent") is not None else "",
            underlying.get("ticker", ""),
            f"${underlying['price']:,.2f}" if underlying.get("price") is not None else "",
        ])

    table = {
        "type": "table",
        "title": f"Options Unified Snapshot ({len(rows)})",
        "data": {"headers": headers, "rows": rows},
    }
    return with_chart_hints(table, DataCategory.COMPARISON, recommended="bar")


def format_stocks_unified_snapshot(data: Any) -> Dict[str, Any]:
    """
    Format get_stocks_unified_snapshot output as viz-json table with chart hints.
    Detects whether results are stocks or options and delegates accordingly.
    """
    results: List[Dict[str, Any]] = []
    if isinstance(data, list):
        results = data
    elif isinstance(data, dict):
        results = data.get("results", data.get("data", []))
        if isinstance(results, dict):
            results = [results]

    if not results:
        table = {
            "type": "table",
            "title": "Stocks Unified Snapshot",
            "data": {
                "headers": ["Message"],
                "rows": [["No snapshot data available"]],
            },
        }
        return with_chart_hints(table, DataCategory.KEY_VALUE)

    # Detect type from first result
    first_type = ""
    for r in results:
        if isinstance(r, dict) and r.get("type"):
            first_type = r["type"]
            break

    if first_type == "options":
        return _format_options_snapshot(results)
    return _format_stocks_snapshot(results)


def format_stocks_previous_day(data: Any) -> Dict[str, Any]:
    """
    Format get_stocks_previous_day output as viz-json table.
    
    Args:
        data: API response with previous day results
    
    Returns:
        Dict with 'table' and 'chartHints' (KEY_VALUE)
    """
    # Extract data
    results: List[Dict[str, Any]] = []
    ticker = "Unknown"
    adjusted = False
    
    if isinstance(data, dict):
        results = data.get("results", [])
        ticker = data.get("ticker", "Unknown")
        adjusted = data.get("adjusted", False)
    
    if not results:
        table = {
            "type": "table",
            "title": f"Stock Previous Day - {ticker}",
            "data": {
                "headers": ["Message"],
                "rows": [["No previous day data available"]]
            }
        }
        return with_chart_hints(table, DataCategory.KEY_VALUE)
    
    bar = results[0]
    
    # Convert timestamp (milliseconds) to date
    timestamp = bar.get("t")
    date_str = _fmt_date(timestamp / 1000) if timestamp else ""
    
    rows = [
        ["Date", date_str],
        ["Ticker", bar.get("T", ticker)],
        ["Open", f"${bar.get('o', 0):,.2f}"],
        ["High", f"${bar.get('h', 0):,.2f}"],
        ["Low", f"${bar.get('l', 0):,.2f}"],
        ["Close", f"${bar.get('c', 0):,.2f}"],
        ["Volume", f"{bar.get('v', 0):,}"],
        ["VWAP", f"${bar.get('vw', 0):,.4f}" if bar.get("vw") else ""],
        ["Trades", f"{bar.get('n', 0):,}" if bar.get("n") else ""],
    ]
    
    # Filter out empty rows
    rows = [[k, v] for k, v in rows if v]
    
    adjusted_label = " (Adjusted)" if adjusted else ""
    table = {
        "type": "table",
        "title": f"Stock Previous Day - {ticker}{adjusted_label}",
        "data": {
            "headers": ["Field", "Value"],
            "rows": rows
        }
    }
    
    # KEY_VALUE data - single day snapshot
    return with_chart_hints(table, DataCategory.KEY_VALUE)


def format_stocks_open_close(data: Any) -> Dict[str, Any]:
    """
    Format get_stocks_open_close output as viz-json table.
    
    Args:
        data: API response with open/close data
    
    Returns:
        Dict with 'table' and 'chartHints' (KEY_VALUE)
    """
    symbol = "Unknown"
    status = ""
    
    if isinstance(data, dict):
        symbol = data.get("symbol", "Unknown")
        status = data.get("status", "")
    
    if status != "OK" or not data.get("open"):
        table = {
            "type": "table",
            "title": f"Stock Open/Close - {symbol}",
            "data": {
                "headers": ["Message"],
                "rows": [["No open/close data available"]]
            }
        }
        return with_chart_hints(table, DataCategory.KEY_VALUE)
    
    raw_date = data.get("from", "")
    date = _fmt_date(raw_date)

    rows = [
        ["Date", date],
        ["Symbol", symbol],
        ["Pre-Market", f"${data.get('preMarket', 0):,.2f}" if data.get("preMarket") else ""],
        ["Open", f"${data.get('open', 0):,.2f}"],
        ["High", f"${data.get('high', 0):,.2f}"],
        ["Low", f"${data.get('low', 0):,.2f}"],
        ["Close", f"${data.get('close', 0):,.2f}"],
        ["After Hours", f"${data.get('afterHours', 0):,.2f}" if data.get("afterHours") else ""],
        ["Volume", f"{data.get('volume', 0):,}"],
    ]
    
    # Filter out empty rows
    rows = [[k, v] for k, v in rows if v]
    
    table = {
        "type": "table",
        "title": f"Stock Open/Close - {symbol} ({raw_date})",
        "data": {
            "headers": ["Field", "Value"],
            "rows": rows
        }
    }
    
    # KEY_VALUE data - single day snapshot
    return with_chart_hints(table, DataCategory.KEY_VALUE)


def format_stocks_grouped(
    data: Any,
    page: int = 1,
    page_size: int = 100,
    total: Optional[int] = None,
) -> Dict[str, Any]:
    """
    Format get_stocks_grouped output as viz-json table with chart hints.

    When *total* is provided the response includes a ``pagination`` object
    so clients can navigate through large result sets.

    Args:
        data: API response with grouped daily results (or pre-sliced page)
        page: Current page number
        page_size: Number of results per page
        total: Total number of results (enables pagination metadata)

    Returns:
        Dict with 'table', 'chartHints' (COMPARISON), and optional 'pagination'
    """
    # Extract data
    results: List[Dict[str, Any]] = []
    adjusted = False

    if isinstance(data, list):
        results = data
    elif isinstance(data, dict):
        results = data.get("results", [])
        adjusted = data.get("adjusted", False)

    if not results:
        table = {
            "type": "table",
            "title": "Stocks Grouped Daily",
            "data": {
                "headers": ["Message"],
                "rows": [["No grouped data available"]],
            },
        }
        return with_chart_hints(table, DataCategory.KEY_VALUE)

    # Curated columns
    headers = ["Ticker", "Open", "High", "Low", "Close", "Volume", "VWAP", "Trades"]

    rows = []
    for bar in results:
        if not isinstance(bar, dict):
            continue
        rows.append([
            bar.get("T", ""),
            f"${bar.get('o', 0):,.2f}",
            f"${bar.get('h', 0):,.2f}",
            f"${bar.get('l', 0):,.2f}",
            f"${bar.get('c', 0):,.2f}",
            f"{bar.get('v', 0):,}",
            f"${bar.get('vw', 0):,.4f}" if bar.get("vw") else "",
            f"{bar.get('n', 0):,}" if bar.get("n") else "",
        ])

    adjusted_label = " (Adjusted)" if adjusted else ""

    if total is not None:
        total_pages = math.ceil(total / page_size) if page_size else 1
        title = (
            f"Stocks Grouped Daily{adjusted_label} "
            f"(Page {page}/{total_pages}, {total} total results)"
        )
    else:
        title = f"Stocks Grouped Daily{adjusted_label} ({len(rows)} results)"

    table = {
        "type": "table",
        "title": title,
        "data": {
            "headers": headers,
            "rows": rows,
        },
    }

    # COMPARISON data - multiple stocks comparison for same day
    result = with_chart_hints(table, DataCategory.COMPARISON, recommended="bar")

    if total is not None:
        total_pages = math.ceil(total / page_size) if page_size else 1
        result["pagination"] = {
            "page": page,
            "pageSize": page_size,
            "totalResults": total,
            "totalPages": total_pages,
            "hasNextPage": page < total_pages,
        }

    return result


def format_stocks_aggregates(data: Any, chart_type: str = "candlestick") -> Dict[str, Any]:
    """
    Format get_stocks_aggregates output as chart JSON.

    Returns chart data directly to save tokens and avoid
    table-to-chart conversion (same pattern as format_historical_bars).

    Args:
        data: API response with aggregate bars containing:
              {"results": [{"t": ..., "o": ..., "h": ..., "l": ..., "c": ..., "v": ..., "vw": ...}], ...}
        chart_type: Chart visualization type (default: "candlestick")

    Returns:
        Dict with chart viz-json format including VWAP
    """
    results: List[Dict[str, Any]] = []
    ticker = ""

    if isinstance(data, dict):
        results = data.get("results", [])
        ticker = data.get("ticker", "")
    elif isinstance(data, list):
        results = data

    if not results:
        # Chart-shaped even when empty; the marker says the window holds no data.
        return {
            "stock": ticker,
            "type": chart_type,
            "title": ticker,
            "data": [],
            "empty": {"reason": "No aggregate data available for this window."},
        }

    chart_data: List[Dict[str, Any]] = []
    for bar in results:
        if not isinstance(bar, dict):
            continue
        timestamp = bar.get("t")
        if not timestamp:
            continue
        try:
            time_str = datetime.fromtimestamp(timestamp / 1000, tz=US_EASTERN).strftime("%Y-%m-%d")
        except (ValueError, TypeError, OSError):
            continue

        point: Dict[str, Any] = {"time": time_str}
        if bar.get("o") is not None:
            point["open"] = bar["o"]
        if bar.get("h") is not None:
            point["high"] = bar["h"]
        if bar.get("l") is not None:
            point["low"] = bar["l"]
        if bar.get("c") is not None:
            point["close"] = bar["c"]
        if bar.get("v") is not None:
            point["volume"] = bar["v"]
        if bar.get("vw") is not None:
            point["vwap"] = bar["vw"]

        chart_data.append(point)

    if chart_data:
        first_date = chart_data[0].get("time", "")
        last_date = chart_data[-1].get("time", "")
        title = f"{ticker} - Price Action ({first_date} - {last_date})"
    else:
        title = f"{ticker} - Stock Aggregates" if ticker else "Stock Aggregates"

    return {
        "stock": ticker,
        "type": chart_type,
        "title": title,
        "data": chart_data,
    }
