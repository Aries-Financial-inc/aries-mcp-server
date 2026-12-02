"""Viz-json formatters for options tools."""

import json
import math
from typing import Any, Dict, List, Optional

from ._format_helpers import _fmt_date, _fmt_datetime_et, _fmt_dollar, _fmt_int
from .chart_hints import DataCategory, with_chart_hints

# Gap marker for a value the feed did not send (same as the equity formatters).
MISSING_VALUE = "\u2014"


def format_options_contracts(data: Any) -> Dict[str, Any]:
    """
    Format get_options_contracts output as viz-json table.
    
    Args:
        data: API response with options contracts
    
    Returns:
        Dict with 'table' and 'chartHints' (KEY_VALUE)
    """
    # Extract data
    symbol = "Unknown"
    expiry = "Unknown"
    calls: List[Dict[str, Any]] = []
    puts: List[Dict[str, Any]] = []
    
    if isinstance(data, dict):
        symbol = data.get("symbol", "Unknown")
        expiry = data.get("expiryDate", "Unknown")
        calls = data.get("calls", [])
        puts = data.get("puts", [])
    
    all_rows = []
    
    # Calls
    if calls:
        all_rows.append(["--- CALLS ---", ""])
        for c in calls[:20]:  # Limit
            if isinstance(c, dict):
                all_rows.append([c.get("symbol", ""), _fmt_dollar(c.get("strikePrice"))])

    # Puts
    if puts:
        all_rows.append(["--- PUTS ---", ""])
        for p in puts[:20]:  # Limit
            if isinstance(p, dict):
                all_rows.append([p.get("symbol", ""), _fmt_dollar(p.get("strikePrice"))])
    
    if not all_rows:
        table = {
            "type": "table",
            "title": f"Options Contracts - {symbol}",
            "data": {
                "headers": ["Message"],
                "rows": [["No contracts available"]]
            }
        }
        return with_chart_hints(table, DataCategory.KEY_VALUE)
    
    # Only the first 20 of each side are shown; say so, or the at-the-money strikes vanish silently.
    truncated = ""
    if len(calls) > 20 or len(puts) > 20:
        truncated = (f"; showing {min(len(calls), 20)} of {len(calls)} calls, {min(len(puts), 20)} of "
                     f"{len(puts)} puts, narrow with min_strike/max_strike")
    table = {
        "type": "table",
        "title": f"Options Contracts - {symbol} (Exp: {expiry}){truncated}",
        "data": {
            "headers": ["Contract Symbol", "Strike Price"],
            "rows": all_rows
        }
    }
    
    return with_chart_hints(table, DataCategory.KEY_VALUE)


def format_options_quotes(data: Any) -> Dict[str, Any]:
    """
    Format get_options_quotes output as viz-json table.
    
    Args:
        data: API response with options quotes
    
    Returns:
        Dict with 'table' and 'chartHints' (KEY_VALUE)
    """
    # Extract results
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
            "title": "Options Quotes",
            "data": {
                "headers": ["Message"],
                "rows": [["No quotes data available"]]
            }
        }
        return with_chart_hints(table, DataCategory.KEY_VALUE)
    
    headers = ["Bid Price", "Bid Size", "Ask Price", "Ask Size", "Timestamp"]
    
    rows = []
    for q in results:
        if not isinstance(q, dict):
            continue
        ts = q.get("sipTimestamp", 0)
        ts_str = _fmt_datetime_et(ts // 1_000_000_000) if ts else ""
        
        rows.append([
            _fmt_dollar(q.get("bidPrice")),
            _fmt_int(q.get("bidSize")),
            _fmt_dollar(q.get("askPrice")),
            _fmt_int(q.get("askSize")),
            ts_str
        ])
    
    table = {
        "type": "table",
        "title": f"Options Quotes ({len(rows)})",
        "data": {
            "headers": headers,
            "rows": rows
        }
    }
    
    return with_chart_hints(table, DataCategory.KEY_VALUE)


def format_options_last_trade(data: Any) -> Dict[str, Any]:
    """
    Format get_options_last_trade output as viz-json table.
    
    Args:
        data: API response with last trade data
    
    Returns:
        Dict with 'table' and 'chartHints' (KEY_VALUE)
    """
    # Extract results
    results: Dict[str, Any] = {}
    if isinstance(data, dict):
        results = data.get("results", data)
    
    if not results:
        table = {
            "type": "table",
            "title": "Options Last Trade",
            "data": {
                "headers": ["Message"],
                "rows": [["No trade data available"]]
            }
        }
        return with_chart_hints(table, DataCategory.KEY_VALUE)
    
    ticker = results.get("ticker", "Unknown")
    
    ts = results.get("sipTimestamp", 0)
    ts_str = _fmt_datetime_et(ts // 1_000_000_000) if ts else ""
    
    table = {
        "type": "table",
        "title": f"Options Last Trade - {ticker}",
        "data": {
            "headers": ["Price", "Size", "Exchange", "Timestamp", "Conditions"],
            "rows": [[
                _fmt_dollar(results.get("price")),
                _fmt_int(results.get("size")),
                str(results.get("exchange", "")),
                ts_str,
                str(results.get("conditions", []))
            ]]
        }
    }
    
    return with_chart_hints(table, DataCategory.KEY_VALUE)


def format_options_trades(data: Any) -> Dict[str, Any]:
    """
    Format get_options_trades output as viz-json table with chart hints.
    
    Args:
        data: API response with options trades
    
    Returns:
        Dict with 'table' and 'chartHints' (TIME_SERIES)
    """
    # Extract results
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
            "title": "Options Trades",
            "data": {
                "headers": ["Message"],
                "rows": [["No trades data available"]]
            }
        }
        return with_chart_hints(table, DataCategory.KEY_VALUE)
    
    headers = ["Price", "Size", "Exchange", "Timestamp", "Conditions"]
    
    rows = []
    for t in results:
        if not isinstance(t, dict):
            continue
        ts = t.get("sipTimestamp", 0)
        ts_str = _fmt_datetime_et(ts // 1_000_000_000) if ts else ""
        
        rows.append([
            _fmt_dollar(t.get("price")),
            _fmt_int(t.get("size")),
            str(t.get("exchange", "")),
            ts_str,
            str(t.get("conditions", []))
        ])
    
    table = {
        "type": "table",
        "title": f"Options Trades ({len(rows)})",
        "data": {
            "headers": headers,
            "rows": rows
        }
    }
    
    # TIME_SERIES data - trades over time
    return with_chart_hints(table, DataCategory.TIME_SERIES, recommended="line")


def format_options_activity(data: Any) -> Dict[str, Any]:
    """
    Format get_options_activity output as viz-json table with chart hints.
    
    Args:
        data: API response with options activity
    
    Returns:
        Dict with 'table' and 'chartHints' (TIME_SERIES)
    """
    # Extract activities
    activities: List[Dict[str, Any]] = []
    if isinstance(data, list):
        activities = data
    elif isinstance(data, dict):
        activities = data.get("activities", data.get("data", []))
        if isinstance(activities, dict):
            activities = [activities]
    
    if not activities:
        table = {
            "type": "table",
            "title": "Options Activity",
            "data": {
                "headers": ["Message"],
                "rows": [["No activity data available"]]
            }
        }
        return with_chart_hints(table, DataCategory.KEY_VALUE)
    
    headers = [
        "Time", "Ticker", "Sentiment", "Put/Call", "Strike", 
        "Price", "Size", "Cost Basis", "Expiry", "Type", "Description"
    ]
    
    rows = []
    for a in activities:
        if not isinstance(a, dict):
            continue
        # date/time from this feed are already US Eastern (verified against
        # the UTC `updated` field) — label rather than convert.
        rows.append([
            f"{a.get('date', '')} {a.get('time', '')} ET" if a.get("time") else a.get("date", ""),
            a.get("ticker", ""),
            a.get("sentiment", ""),
            a.get("putCall", ""),
            _fmt_dollar(a.get("strikePrice")),
            _fmt_dollar(a.get("price")),
            _fmt_int(a.get("size")),
            _fmt_dollar(a.get("costBasis")),
            _fmt_date(a.get("dateExpiration")),
            a.get("optionActivityType", ""),
            a.get("description", "")
        ])
    
    table = {
        "type": "table",
        "title": f"Options Activity ({len(rows)})",
        "data": {
            "headers": headers,
            "rows": rows
        }
    }
    
    # TIME_SERIES data - activity over time
    return with_chart_hints(table, DataCategory.TIME_SERIES, recommended="bar")


def format_options_previous_day(data: Any) -> Dict[str, Any]:
    """
    Format get_options_previous_day output as viz-json table.
    
    Args:
        data: API response with previous day data
    
    Returns:
        Dict with 'table' and 'chartHints' (KEY_VALUE)
    """
    ticker = "Unknown"
    date = None
    if isinstance(data, dict):
        ticker = data.get("ticker", "Unknown")
        date = data.get("date")  # shown when the feed sends one (plan 41/27 C27-09)
    
    if not data or not isinstance(data, dict):
        table = {
            "type": "table",
            "title": f"Options Previous Day - {ticker}",
            "data": {
                "headers": ["Message"],
                "rows": [["No previous day data available"]]
            }
        }
        return with_chart_hints(table, DataCategory.KEY_VALUE)
    
    table = {
        "type": "table",
        "title": f"Options Previous Day - {ticker}" + (f" ({date})" if date else " (date not reported)"),
        "data": {
            "headers": ["Open", "High", "Low", "Close", "Volume", "VWAP", "Transactions"],
            "rows": [[
                _fmt_dollar(data.get("open")),
                _fmt_dollar(data.get("high")),
                _fmt_dollar(data.get("low")),
                _fmt_dollar(data.get("close")),
                _fmt_int(data.get("volume")),
                _fmt_dollar(data.get("volumeWeighted")),
                _fmt_int(data.get("transactionCount"))
            ]]
        }
    }
    
    return with_chart_hints(table, DataCategory.KEY_VALUE)


def format_options_open_close(data: Any, requested_date: Optional[str] = None) -> Dict[str, Any]:
    """
    Format get_options_open_close output as viz-json table.
    
    Args:
        data: API response with open/close data
    
    Returns:
        Dict with 'table' and 'chartHints' (KEY_VALUE)
    """
    ticker = "Unknown"
    date = "Unknown"
    if isinstance(data, dict):
        ticker = data.get("ticker", "Unknown")
        # The feed's bar date wins; without one, name the date the caller asked for.
        date = data.get("date") or (f"requested {requested_date}" if requested_date else "date not reported")
    
    if not data or not isinstance(data, dict):
        table = {
            "type": "table",
            "title": f"Options Open/Close - {ticker}",
            "data": {
                "headers": ["Message"],
                "rows": [["No open/close data available"]]
            }
        }
        return with_chart_hints(table, DataCategory.KEY_VALUE)
    
    table = {
        "type": "table",
        "title": f"Options Open/Close - {ticker} ({date})",
        "data": {
            "headers": ["Open", "High", "Low", "Close", "Volume", "After Hours", "Pre Market"],
            "rows": [[
                _fmt_dollar(data.get("open")),
                _fmt_dollar(data.get("high")),
                _fmt_dollar(data.get("low")),
                _fmt_dollar(data.get("close")),
                _fmt_int(data.get("volume")),
                _fmt_dollar(data.get("afterHours")),
                _fmt_dollar(data.get("preMarket"))
            ]]
        }
    }
    
    return with_chart_hints(table, DataCategory.KEY_VALUE)


def format_options_expiry_dates(data: Any) -> Dict[str, Any]:
    """
    Format get_options_expiry_dates output as viz-json table.
    
    Args:
        data: API response with expiry dates
    
    Returns:
        Dict with 'table' and 'chartHints' (KEY_VALUE)
    """
    # Extract data
    symbol = "Unknown"
    expiry_dates: List[str] = []
    
    if isinstance(data, dict):
        symbol = data.get("symbol", "Unknown")
        expiry_dates = data.get("expiryDates", data.get("data", []))
    elif isinstance(data, list):
        expiry_dates = data
    
    if not expiry_dates:
        table = {
            "type": "table",
            "title": f"Options Expiry Dates - {symbol}",
            "data": {
                "headers": ["Message"],
                "rows": [["No expiry dates available"]]
            }
        }
        return with_chart_hints(table, DataCategory.KEY_VALUE)
    
    table = {
        "type": "table",
        "title": f"Options Expiry Dates - {symbol} ({len(expiry_dates)})",
        "data": {
            "headers": ["Expiry Date"],
            "rows": [[_fmt_date(date)] for date in expiry_dates]
        }
    }
    
    return with_chart_hints(table, DataCategory.KEY_VALUE)


def _as_unified_snapshot_item(item: Any) -> Any:
    """Map a /v1/options/snapshot item onto the unified-snapshot keys.

    This endpoint nests the ticker under ``details`` and the session under
    ``day``; the chain row builder reads top-level ``ticker`` and ``session``,
    so Contract / Volume / Change % rendered blank. Keys already present win.
    """
    if not isinstance(item, dict):
        return item
    details = item.get("details") or {}
    return {"ticker": details.get("ticker", ""), "session": item.get("day"), **item}


def format_options_chain(
    data: Any,
    symbol: str = "Unknown",
    next_page: Optional[str] = None,
    table_title: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Format options chain snapshot with IV, Greeks, and contract details.

    Uses the unified snapshot response which includes impliedVolatility
    and greeks per contract.

    Args:
        data: API response from unified snapshot with type=options
        symbol: Underlying symbol for the title
        next_page: Pagination cursor for the next page of results
        table_title: Title to use in place of the default

    Returns:
        Dict with 'table' and 'chartHints'
    """
    results: List[Dict[str, Any]] = []
    if isinstance(data, list):
        results = data
    elif isinstance(data, dict):
        results = data.get("results", data.get("data", []))
        if isinstance(results, dict):
            results = [results]

    if not results:
        # An empty window is not an empty chain: a filter can match nothing here
        # while later windows still hold matches (e.g. contract_type="put" when
        # this window is all calls). Keep the cursor — and say so in the message,
        # since a bare "no data" reads as "no such contracts exist" and the scan
        # stops early.
        message = (
            "No matches in this window; more contracts remain — call again "
            f"with next='{next_page}' to keep scanning."
            if next_page
            else "No options chain data available"
        )
        table = {
            "type": "table",
            "title": table_title or f"Options Chain - {symbol}",
            "data": {
                "headers": ["Message"],
                "rows": [[message]],
            },
        }
        if next_page:
            table["metadata"] = {"nextPage": next_page, "nextParam": "next"}
        return with_chart_hints(table, DataCategory.KEY_VALUE)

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
            _fmt_date(details.get("expirationDate")),
            f"${last_quote['bid']:,.2f}" if last_quote.get("bid") is not None else "",
            f"${last_quote['ask']:,.2f}" if last_quote.get("ask") is not None else "",
            f"${last_quote['midpoint']:,.2f}" if last_quote.get("midpoint") is not None else "",
            f"${last_trade['price']:,.2f}" if last_trade.get("price") else "",
            f"${item['breakEvenPrice']:,.2f}" if item.get("breakEvenPrice") is not None else "",
            f"{iv * 100:.2f}%" if iv is not None else "",
            f"{greeks['delta']:.4f}" if greeks.get("delta") is not None else "",
            f"{item['openInterest']:,}" if item.get("openInterest") is not None else "",
            f"{session['volume']:,}" if session.get("volume") else "",
            MISSING_VALUE if session.get("changePercent") is None else f"{session['changePercent']:.2f}%",
            underlying.get("ticker", ""),
            f"${underlying['price']:,.2f}" if underlying.get("price") is not None else "",
        ])

    # Plan 41/27 C27-07: every row without a change % names the gap in the title.
    chg_absent = all(
        isinstance(r, dict) and ((r.get("session") or {}).get("changePercent") is None)
        for r in results
    )
    chg_note = " — change % not in feed" if chg_absent else ""

    table = {
        "type": "table",
        "title": table_title or f"Options Chain - {symbol} ({len(rows)} contracts){chg_note}",
        "data": {"headers": headers, "rows": rows},
    }

    if next_page:
        table["metadata"] = {"nextPage": next_page, "nextParam": "next"}

    return with_chart_hints(table, DataCategory.COMPARISON, recommended="bar")


_UNUSUAL_DOLLAR_KEYS = ("price", "cost", "value", "bid", "ask", "premium", "strike")
_UNUSUAL_INT_KEYS = ("size", "volume", "count", "qty", "quantity")


def _format_unusual_activity_cell(key: str, value: Any) -> str:
    """Format a dynamic-header cell based on a heuristic over the key name.

    Currency-y fields render as ``$X,XXX.XX``, count-y fields as comma-int,
    everything else falls back to ``str()``. Keeps the dynamic-header
    formatter usable across response-shape changes while still rendering
    money columns the way the LLM expects.
    """
    if value is None or value == "":
        return ""
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if isinstance(value, (list, dict)):
        try:
            return json.dumps(value)
        except (TypeError, ValueError):
            return str(value)
    key_lower = key.lower()
    if key_lower == "timestamp":
        return _fmt_datetime_et(value)
    if any(tok in key_lower for tok in _UNUSUAL_DOLLAR_KEYS):
        return _fmt_dollar(value)
    if any(tok in key_lower for tok in _UNUSUAL_INT_KEYS):
        return _fmt_int(value)
    return str(value)


def format_options_unusual_activity(
    data: Any,
    symbol: str,
    page: int = 1,
    page_size: int = 50,
    total: Optional[int] = None,
) -> Dict[str, Any]:
    """Format per-symbol unusual options activity as a viz-json table.

    Uses dynamic headers extracted from the first item's keys so that the
    formatter is resilient to changes in the API response shape.

    When *total* is provided the response includes a ``pagination`` object
    so clients can navigate through large result sets.
    """
    if isinstance(data, list):
        activities = data
    elif isinstance(data, dict):
        activities = data.get("activities", data.get("data", data.get("results", [])))
    else:
        activities = []

    if not activities:
        table = {
            "type": "table",
            "title": f"Options Unusual Activity - {symbol}",
            "data": {
                "headers": ["Message"],
                "rows": [["No unusual activity data available"]],
            },
        }
        return with_chart_hints(table, DataCategory.KEY_VALUE)

    if isinstance(activities[0], dict):
        seen: set = set()
        headers: List[str] = []
        for a in activities:
            if isinstance(a, dict):
                for key in a:
                    if key not in seen:
                        seen.add(key)
                        headers.append(key)
        rows: List[List[str]] = []
        for a in activities:
            row: List[str] = []
            for header in headers:
                row.append(_format_unusual_activity_cell(header, a.get(header, "")))
            rows.append(row)
    else:
        headers = ["Value"]
        rows = [[str(a)] for a in activities]

    # Build title with pagination context
    if total is not None:
        total_pages = math.ceil(total / page_size) if page_size else 1
        title = (
            f"Options Unusual Activity - {symbol} "
            f"(Page {page}/{total_pages}, {total} total results)"
        )
    else:
        title = f"Options Unusual Activity - {symbol} ({len(activities)})"

    table = {
        "type": "table",
        "title": title,
        "data": {
            "headers": headers,
            "rows": rows,
        },
    }

    result = with_chart_hints(table, DataCategory.COMPARISON, recommended="bar")

    # Attach pagination metadata when total is known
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


# ── Options Snapshot Chain ─────────────────────────────────────────────

_SNAPSHOT_CHAIN_HEADERS = [
    "Contract", "Type", "Strike", "Expiry", "Bid", "Ask", "Midpoint",
    "Last Price", "Break Even", "FMV", "Delta", "OI", "Volume",
    "Day Change %", "VWAP", "Underlying", "Underlying Price",
]


def _sc_fmt_dollar(value: Any) -> str:
    if value is None:
        return ""
    try:
        return f"${float(value):,.2f}"
    except (ValueError, TypeError):
        return ""


def _sc_fmt_pct(value: Any) -> str:
    if value is None:
        return ""
    try:
        return f"{float(value):.2f}%"
    except (ValueError, TypeError):
        return ""


def _sc_fmt_int(value: Any) -> str:
    if value is None or value == "":
        return ""
    try:
        return f"{int(value):,}"
    except (ValueError, TypeError):
        return ""


def _build_snapshot_chain_row(item: Dict[str, Any]) -> List[str]:
    """Build a single formatted row for a snapshot chain item."""
    details = item.get("details", {}) or {}
    greeks = item.get("greeks", {}) or {}
    last_quote = item.get("lastQuote", {}) or {}
    last_trade = item.get("lastTrade", {}) or {}
    day = item.get("day", {}) or {}
    underlying = item.get("underlyingAsset", {}) or {}

    return [
        details.get("ticker", ""),
        details.get("contractType", ""),
        _sc_fmt_dollar(details.get("strikePrice")),
        details.get("expirationDate", ""),
        _sc_fmt_dollar(last_quote.get("bid")),
        _sc_fmt_dollar(last_quote.get("ask")),
        _sc_fmt_dollar(last_quote.get("midpoint")),
        _sc_fmt_dollar(last_trade.get("price")),
        _sc_fmt_dollar(item.get("breakEvenPrice")),
        _sc_fmt_dollar(item.get("fmv")),
        f"{greeks['delta']:.4f}" if greeks.get("delta") is not None else "",
        _sc_fmt_int(item.get("openInterest")),
        _sc_fmt_int(day.get("volume")),
        MISSING_VALUE if day.get("changePercent") is None else _sc_fmt_pct(day.get("changePercent")),
        _sc_fmt_dollar(day.get("vwap")),
        underlying.get("ticker", ""),
        _sc_fmt_dollar(underlying.get("price")),
    ]


def format_options_snapshot_chain(
    data: Dict[str, Any],
    underlying_asset: str = "",
) -> Dict[str, Any]:
    """Format options snapshot chain response as a viz-json table."""
    results = data.get("results", [])

    if not results:
        table = {
            "type": "table",
            "title": f"Options Snapshot Chain - {underlying_asset}",
            "data": {
                "headers": ["Message"],
                "rows": [["No snapshot chain data available"]],
            },
        }
        return with_chart_hints(table, DataCategory.KEY_VALUE)

    rows = [
        _build_snapshot_chain_row(item)
        for item in results
        if isinstance(item, dict)
    ]

    table = {
        "type": "table",
        "title": f"Options Snapshot Chain - {underlying_asset} ({len(rows)})",
        "data": {
            "headers": _SNAPSHOT_CHAIN_HEADERS,
            "rows": rows,
        },
    }

    return with_chart_hints(table, DataCategory.COMPARISON, recommended="bar")


# ── Volatility Surface ───────────────────────────────────────────────


def _classify_skew(diff: float) -> str:
    """Classify skew direction from low-strike minus high-strike IV difference."""
    if diff > 5:
        return "strongly negative (puts priced higher)"
    elif diff > 2:
        return "moderately negative"
    elif diff > -2:
        return "relatively flat"
    elif diff > -5:
        return "moderately positive"
    else:
        return "strongly positive (calls priced higher)"


def _compute_skew_label(
    z_matrix: List[List[Optional[float]]],
    strikes: List[float],
    spot_price: float,
) -> str:
    """Classify the volatility skew from the surface data."""
    if not strikes or not z_matrix:
        return "insufficient data"

    n = len(strikes)
    low_q = n // 4
    high_q = n - n // 4 - 1

    low_ivs = [row[low_q] for row in z_matrix if low_q < len(row) and row[low_q] is not None]
    high_ivs = [row[high_q] for row in z_matrix if high_q < len(row) and row[high_q] is not None]

    if not low_ivs or not high_ivs:
        return "insufficient data"

    avg_low = sum(low_ivs) / len(low_ivs)
    avg_high = sum(high_ivs) / len(high_ivs)
    return _classify_skew(avg_low - avg_high)


def _compute_smile_skew_label(
    iv_values: List[Optional[float]],
    strikes: List[float],
) -> str:
    """Classify the volatility skew from a single-expiry IV smile."""
    values = [v for v in iv_values if v is not None]
    if len(values) < 4 or not strikes:
        return "insufficient data"

    n = len(iv_values)
    low_q = n // 4
    high_q = n - n // 4 - 1

    low_iv = iv_values[low_q]
    high_iv = iv_values[high_q]

    if low_iv is None or high_iv is None:
        return "insufficient data"

    return _classify_skew(low_iv - high_iv)


def _compute_term_structure_label(
    atm_ivs: List[float],
    dte_values: List[int],
) -> str:
    """Classify the term structure from near-term to far-term ATM IV."""
    if len(atm_ivs) < 2 or len(dte_values) < 2:
        return "insufficient data"

    near_iv = atm_ivs[0]
    far_iv = atm_ivs[-1]
    diff = far_iv - near_iv

    if diff > 3:
        return "upward sloping (contango)"
    elif diff > -3:
        return "relatively flat"
    else:
        return "inverted (backwardation)"


def format_volatility_surface(
    symbol: str,
    spot_price: float,
    z_all: List[List[Optional[float]]],
    z_calls: List[List[Optional[float]]],
    z_puts: List[List[Optional[float]]],
    strikes: List[float],
    dte_values: List[int],
    expiry_dates: List[str],
    contracts_with_iv: int,
    total_contracts: int,
    expiry_selection: Optional[Dict[str, Any]] = None,
    term_structure_strike: Optional[float] = None,
    term_structure_at_strike: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Build a 3d_surface viz-json with all/calls/puts z-matrices.

    ``expiry_selection`` (how the expiries were chosen and what was dropped)
    and ``term_structure_at_strike`` go into the summary only when given.
    """
    # --- Compute summary statistics (based on "all" matrix) ---
    all_ivs: List[float] = [
        v for row in z_all for v in row if v is not None
    ]
    iv_min = round(min(all_ivs), 2) if all_ivs else 0.0
    iv_max = round(max(all_ivs), 2) if all_ivs else 0.0
    iv_mean = round(sum(all_ivs) / len(all_ivs), 2) if all_ivs else 0.0

    n_strikes = len(strikes)
    atm_idx = min(range(n_strikes), key=lambda i: abs(strikes[i] - spot_price)) if strikes else 0
    atm_strike = strikes[atm_idx] if atm_idx < n_strikes else spot_price
    atm_ivs = [row[atm_idx] for row in z_all if atm_idx < len(row) and row[atm_idx] is not None]
    atm_iv = round(sum(atm_ivs) / len(atm_ivs), 2) if atm_ivs else iv_mean

    # Near-term vs far-term ATM IV (actual values behind term structure label)
    near_atm_iv = round(atm_ivs[0], 2) if atm_ivs else None
    far_atm_iv = round(atm_ivs[-1], 2) if atm_ivs else None

    # Wing IVs — OTM put wing (low strikes) vs OTM call wing (high strikes)
    low_wing_idx = max(0, n_strikes // 10)
    high_wing_idx = min(n_strikes - 1, n_strikes - n_strikes // 10 - 1)
    # Average wing IV across expiries for a stable reading
    low_wing_vals = [row[low_wing_idx] for row in z_all if low_wing_idx < len(row) and row[low_wing_idx] is not None]
    high_wing_vals = [row[high_wing_idx] for row in z_all if high_wing_idx < len(row) and row[high_wing_idx] is not None]
    low_wing_iv = round(sum(low_wing_vals) / len(low_wing_vals), 2) if low_wing_vals else None
    high_wing_iv = round(sum(high_wing_vals) / len(high_wing_vals), 2) if high_wing_vals else None
    low_wing_strike = strikes[low_wing_idx] if low_wing_idx < n_strikes else None
    high_wing_strike = strikes[high_wing_idx] if high_wing_idx < n_strikes else None

    skew = _compute_skew_label(z_all, strikes, spot_price)
    term_structure = _compute_term_structure_label(atm_ivs, dte_values)

    pct = round(contracts_with_iv / total_contracts * 100, 1) if total_contracts else 0.0

    summary = {
        "spot_price": spot_price,
        "expiry_dates": expiry_dates,
        "dte_values": dte_values,
        "strike_range": [strikes[0], strikes[-1]] if strikes else [],
        "num_strikes": n_strikes,
        "atm_strike": atm_strike,
        "iv_stats": {"min": iv_min, "max": iv_max, "mean": iv_mean, "atm_iv": atm_iv},
        "term_structure_ivs": {
            "near_dte": dte_values[0] if dte_values else None,
            "near_atm_iv": near_atm_iv,
            "far_dte": dte_values[-1] if dte_values else None,
            "far_atm_iv": far_atm_iv,
        },
        "wings": {
            "low_strike": low_wing_strike,
            "low_iv": low_wing_iv,
            "high_strike": high_wing_strike,
            "high_iv": high_wing_iv,
        },
        "data_quality": {
            "contracts_with_iv": contracts_with_iv,
            "total_contracts": total_contracts,
            "pct": pct,
        },
        "skew": skew,
        "term_structure": term_structure,
    }
    if expiry_selection is not None:
        summary["expiry_selection"] = expiry_selection
    if term_structure_at_strike is not None:
        summary["term_structure_strike"] = term_structure_strike
        summary["term_structure_at_strike"] = term_structure_at_strike

    return {
        "type": "3d_surface",
        "symbol": symbol,
        "title": f"{symbol} Implied Volatility Surface",
        "data": {
            "z": z_all,
            "zCalls": z_calls,
            "zPuts": z_puts,
            "x": strikes,
            "y": dte_values,
            "expiryDates": expiry_dates,
        },
        "summary": summary,
    }


# ── IV Smile (2D) ──────────────────────────────────────────────────────


def format_iv_smile(
    symbol: str,
    spot_price: float,
    strikes: List[float],
    call_ivs: Optional[List[Optional[float]]],
    put_ivs: Optional[List[Optional[float]]],
    combined_ivs: List[Optional[float]],
    expiry_date: str,
    dte: int,
    contracts_with_iv: int,
    total_contracts: int,
    requested_expiry_date: Optional[str] = None,
    expiry_note: Optional[str] = None,
) -> Dict[str, Any]:
    """Build an iv_smile viz-json with an embedded summary for the LLM.

    When the requested expiry was not listed, ``requested_expiry_date`` and
    ``expiry_note`` name the substitution in the summary.
    """
    all_ivs: List[float] = [v for v in combined_ivs if v is not None]
    iv_min = round(min(all_ivs), 2) if all_ivs else 0.0
    iv_max = round(max(all_ivs), 2) if all_ivs else 0.0
    iv_mean = round(sum(all_ivs) / len(all_ivs), 2) if all_ivs else 0.0

    n = len(strikes)
    atm_idx = (
        min(range(n), key=lambda i: abs(strikes[i] - spot_price))
        if strikes else 0
    )
    atm_iv = combined_ivs[atm_idx] if atm_idx < len(combined_ivs) and combined_ivs[atm_idx] is not None else iv_mean
    atm_iv = round(atm_iv, 2)
    atm_strike = strikes[atm_idx] if atm_idx < n else spot_price

    # Wing IVs — 10th and 90th percentile strikes for smile shape context
    low_wing_idx = max(0, n // 10)
    high_wing_idx = min(n - 1, n - n // 10 - 1)
    low_wing_iv = combined_ivs[low_wing_idx] if low_wing_idx < len(combined_ivs) and combined_ivs[low_wing_idx] is not None else None
    high_wing_iv = combined_ivs[high_wing_idx] if high_wing_idx < len(combined_ivs) and combined_ivs[high_wing_idx] is not None else None
    low_wing_strike = strikes[low_wing_idx] if low_wing_idx < n else None
    high_wing_strike = strikes[high_wing_idx] if high_wing_idx < n else None

    # Put/call differential at ATM
    put_call_diff = None
    if call_ivs is not None and put_ivs is not None and atm_idx < len(call_ivs) and atm_idx < len(put_ivs):
        c = call_ivs[atm_idx]
        p = put_ivs[atm_idx]
        if c is not None and p is not None:
            put_call_diff = round(p - c, 2)

    skew = _compute_smile_skew_label(combined_ivs, strikes)
    pct = round(contracts_with_iv / total_contracts * 100, 1) if total_contracts else 0.0

    summary = {
        "spot_price": spot_price,
        "expiry_date": expiry_date,
        "dte": dte,
        "strike_range": [strikes[0], strikes[-1]] if strikes else [],
        "num_strikes": n,
        "atm_strike": atm_strike,
        "iv_stats": {"min": iv_min, "max": iv_max, "mean": iv_mean, "atm_iv": atm_iv},
        "wings": {
            "low_strike": low_wing_strike,
            "low_iv": round(low_wing_iv, 2) if low_wing_iv is not None else None,
            "high_strike": high_wing_strike,
            "high_iv": round(high_wing_iv, 2) if high_wing_iv is not None else None,
        },
        "put_call_atm_diff": put_call_diff,
        "data_quality": {
            "contracts_with_iv": contracts_with_iv,
            "total_contracts": total_contracts,
            "pct": pct,
        },
        "skew": skew,
    }
    if expiry_note:
        summary["requested_expiry_date"] = requested_expiry_date
        summary["expiry_note"] = expiry_note

    data: Dict[str, Any] = {"x": strikes, "combined": combined_ivs}
    if call_ivs is not None:
        data["calls"] = call_ivs
    if put_ivs is not None:
        data["puts"] = put_ivs

    title = f"{symbol} IV Smile \u2014 {expiry_date} ({dte} DTE)"

    # Tabular view of the smile. The markdown converter (default output) can
    # only render tables \u2014 without this it degrades to "No data available"
    # even when the smile has data.
    headers = ["Strike"]
    if call_ivs is not None:
        headers.append("Call IV %")
    if put_ivs is not None:
        headers.append("Put IV %")
    headers.append("IV %")
    rows = []
    for i, strike in enumerate(strikes):
        row: List[Any] = [f"${strike:.2f}"]
        if call_ivs is not None:
            row.append(call_ivs[i] if i < len(call_ivs) else None)
        if put_ivs is not None:
            row.append(put_ivs[i] if i < len(put_ivs) else None)
        row.append(combined_ivs[i] if i < len(combined_ivs) else None)
        rows.append(row)

    return {
        "type": "iv_smile",
        "symbol": symbol,
        "title": title,
        "table": {
            "type": "table",
            "title": title,
            "data": {"headers": headers, "rows": rows},
        },
        "data": data,
        "summary": summary,
    }