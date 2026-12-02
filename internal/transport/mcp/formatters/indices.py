"""Viz-json formatters for indices tools."""

from typing import Any, Dict, List, Optional, Sequence

from ._format_helpers import _fmt_date
from .chart_hints import DataCategory, with_chart_hints

# Gap marker for a value the feed did not send (same as the equity formatters).
MISSING_VALUE = "\u2014"

# Plan 41/27 C27-03 (LD-1): an index bars call over this many bars is refused with a
# validation error. The chart-bars table keeps the newest rows up to its own cap.
INDEX_BARS_MAX = 1000
INDEX_CHART_ROWS_MAX = 250


def index_bars_over_cap_message(
    n: int, span_days: Optional[int] = None, precision: Optional[str] = None,
) -> str:
    """The remedy comes first: sanitize_message keeps only the first 300 characters."""
    where = f" over {span_days} days at precision {precision}" if span_days is not None else ""
    return (
        f"Use precision Days or a narrower window: {n} bars{where} requested, the limit is "
        f"{INDEX_BARS_MAX:,} per call. Use Days for spans longer than a few sessions; about two "
        "sessions at 1-minute precision fit."
    )


def _empty_table_result(title: str, message: str) -> Dict[str, Any]:
    """A viz-json result for an empty case. ``empty.reason`` marks that the result holds no data."""
    return {
        "table": {
            "type": "table",
            "title": title,
            "data": {"headers": ["Message"], "rows": [[message]]},
        },
        "chartHints": None,
        "empty": {"reason": message},
    }


def format_indices_chart_bars(data: Any) -> Dict[str, Any]:
    """
    Format get_indices_chart_bars output as viz-json table with chart hints.

    Over INDEX_CHART_ROWS_MAX bars, the newest rows are kept and the title says so.
    
    Args:
        data: API response with chartBars array
    
    Returns:
        Dict with 'table' and 'chartHints' (OHLCV)
    """
    # Extract data
    bars: List[Dict[str, Any]] = []
    symbol = "Unknown"
    index_name = ""
    
    if isinstance(data, dict):
        bars = data.get("chartBars", data.get("bars", []))
        symbol = data.get("symbol", "Unknown")
        index_name = data.get("indexName", "")
    elif isinstance(data, list):
        bars = data
    
    if not bars:
        table = {
            "type": "table",
            "title": f"Index Chart Bars - {symbol}",
            "data": {
                "headers": ["Message"],
                "rows": [["No chart bars data available"]]
            }
        }
        return with_chart_hints(table, DataCategory.KEY_VALUE)

    total = len(bars)
    note = ""
    if total > INDEX_CHART_ROWS_MAX:
        bars = sorted(
            bars, key=lambda b: (b.get("startDate") or "", b.get("startTime") or ""),
        )[-INDEX_CHART_ROWS_MAX:]
        note = f" — showing the newest {INDEX_CHART_ROWS_MAX} of {total} bars"
    
    # Curated columns
    headers = ["Date", "Time", "Open", "High", "Low", "Close", "Trades", "TWAP", "VWAP", "Session"]
    
    rows = []
    for bar in bars:
        if not isinstance(bar, dict):
            continue
        # Format time (remove seconds if present)
        time_str = bar.get("startTime", "")
        if time_str and len(time_str) > 5:
            time_str = time_str[:5]
        
        rows.append([
            _fmt_date(bar.get("startDate")),
            time_str,
            f"{bar.get('open', 0):,.2f}",
            f"{bar.get('high', 0):,.2f}",
            f"{bar.get('low', 0):,.2f}",
            f"{bar.get('close', 0):,.2f}",
            f"{bar.get('trades', 0):,}" if bar.get("trades") else "",
            f"{bar.get('twap', 0):,.2f}" if bar.get("twap") else "",
            f"{bar.get('vwap', 0):,.2f}" if bar.get("vwap") else "",
            bar.get("session", "")
        ])
    
    title = f"Index Chart Bars - {symbol}"
    if index_name:
        title = f"Index Chart Bars - {index_name} ({symbol})"
    
    table = {
        "type": "table",
        "title": f"{title} ({len(rows)}){note}",
        "data": {
            "headers": headers,
            "rows": rows
        }
    }
    
    # OHLCV data - candlestick/line charts for index price history
    result = with_chart_hints(table, DataCategory.OHLCV, recommended="candlestick")
    if total > INDEX_CHART_ROWS_MAX:
        result["truncated"] = True
        result["completeness"] = {
            "shown": INDEX_CHART_ROWS_MAX,
            "total": total,
            "note": "Newest bars only; use a narrower window for earlier bars.",
        }
    return result


def format_indices_bars(data: Any) -> Dict[str, Any]:
    """
    Format get_indices_bars output as viz-json table with chart hints.

    Expects API response shape:
      - index: { indexName, symbol, indexGroup?, valoren?, currency? }
      - bars: [ { startDate, startTime, endDate?, endTime?, utcOffset?, open, high, low, close, volume? }, ... ]

    Args:
        data: API response with "index" object and "bars" array

    Returns:
        Dict with 'table' and 'chartHints' (OHLCV)
    """
    # Extract data
    bars: List[Dict[str, Any]] = []
    symbol = "Unknown"
    index_name = ""

    if isinstance(data, dict):
        index_info = data.get("index", {})
        bars = data.get("bars", [])
        symbol = index_info.get("symbol", "Unknown")
        index_name = index_info.get("indexName", "")
    elif isinstance(data, list):
        bars = data

    if not bars:
        table = {
            "type": "table",
            "title": f"Index Bars - {symbol}",
            "data": {
                "headers": ["Message"],
                "rows": [["No bars data available"]]
            }
        }
        return with_chart_hints(table, DataCategory.KEY_VALUE)

    # Curated columns: match API bar fields (startDate, startTime, OHLC, volume)
    headers = ["Date", "Time", "Open", "High", "Low", "Close", "Volume"]

    rows = []
    for bar in bars:
        if not isinstance(bar, dict):
            continue
        time_str = bar.get("startTime", "")

        vol = bar.get("volume")
        volume_str = f"{int(vol):,}" if vol is not None and vol != "" else "0"

        rows.append([
            _fmt_date(bar.get("startDate")),
            time_str,
            f"{bar.get('open', 0):,.2f}",
            f"{bar.get('high', 0):,.2f}",
            f"{bar.get('low', 0):,.2f}",
            f"{bar.get('close', 0):,.2f}",
            volume_str,
        ])
    
    title = f"Index Bars - {symbol}"
    if index_name:
        title = f"Index Bars - {index_name} ({symbol})"
    
    table = {
        "type": "table",
        "title": f"{title} ({len(rows)})",
        "data": {
            "headers": headers,
            "rows": rows
        }
    }
    
    # OHLCV data - candlestick/line charts for index price history
    return with_chart_hints(table, DataCategory.OHLCV, recommended="candlestick")


# The message when no requested identifier returned data (plan 41/27 C27-04).
REALTIME_EMPTY_MSG = (
    "No realtime data found for the requested indices. Verify the identifier format "
    "(e.g., SPX.IND_CBOM) and identifier_type (e.g., Symbol)."
)


def format_indices_realtime_values(
    data: Any,
    table_title: Optional[str] = None,
    requested_symbols: Sequence[str] = (),
) -> Dict[str, Any]:
    """
    Format get_indices_realtime_values output as viz-json table with chart hints.

    An identifier with no data is skipped, and the title names it. The rows that came back are kept.
    
    Args:
        data: API response with items array
        table_title: Caller's title; when set, no gap note is added
        requested_symbols: The symbols the caller asked for, to name any with no data

    Returns:
        Dict with 'table' and 'chartHints' (COMPARISON)
    """
    # Extract items array
    items: List[Dict[str, Any]] = []
    if isinstance(data, list):
        items = data
    elif isinstance(data, dict):
        items = data.get("items", data.get("data", []))
        if isinstance(items, dict):
            items = [items]
    
    if not items:
        return _empty_table_result(
            table_title or "Indices Realtime Values",
            "No realtime index data available",
        )
    
    # Curated columns
    headers = ["Symbol", "Index Name", "Last", "Change", "Change %", "Open", "High", "Low", "52W High", "52W Low", "Date/Time"]
    
    rows = []
    returned: set = set()
    for item in items:
        if not isinstance(item, dict):
            continue
        index_info = item.get("index", {})
        value = item.get("value", {})

        # An item with no data is skipped; the title names the requested identifier.
        if not index_info or not value:
            continue
        returned.add((index_info.get("symbol") or "").upper())

        # Format change with +/- sign
        change = value.get("changeFromPreviousClose")
        change_str = ""
        if change is not None:
            change_str = f"+{change:.2f}" if change >= 0 else f"{change:.2f}"

        # Format percent change with +/- sign
        pct_change = value.get("percentChangeFromPreviousClose")
        pct_change_str = ""
        if pct_change is not None:
            pct_change_str = f"+{pct_change:.2f}%" if pct_change >= 0 else f"{pct_change:.2f}%"

        # Format date/time
        date = value.get("date", "")
        time = value.get("time", "")
        combined = f"{date} {time}".strip()
        datetime_str = _fmt_date(combined, with_time=True) if combined else ""

        rows.append([
            index_info.get("symbol", ""),
            index_info.get("indexName", ""),
            f"{value.get('last', 0):,.2f}" if value.get("last") else "",
            change_str,
            pct_change_str,
            f"{value.get('open', 0):,.2f}" if value.get("open") else "",
            f"{value.get('high', 0):,.2f}" if value.get("high") else "",
            f"{value.get('low', 0):,.2f}" if value.get("low") else "",
            f"{value.get('high52Weeks', 0):,.2f}" if value.get("high52Weeks") else "",
            f"{value.get('low52Weeks', 0):,.2f}" if value.get("low52Weeks") else "",
            datetime_str
        ])

    if not rows:
        return _empty_table_result(table_title or "Indices Realtime Values", REALTIME_EMPTY_MSG)
    missing = [s for s in requested_symbols if s.upper() not in returned]
    title = table_title or f"Indices Realtime Values ({len(rows)})"
    if missing and not table_title:
        title += f" — no data for {', '.join(missing)}; check search_indices"
    
    table = {
        "type": "table",
        "title": title,
        "data": {
            "headers": headers,
            "rows": rows
        }
    }
    
    # COMPARISON data - multiple indices comparison
    return with_chart_hints(table, DataCategory.COMPARISON, recommended="bar")


def format_indices_list(
    data: Any,
    page: int = 1,
    page_size: int = 50,
    total: Optional[int] = None,
    table_title: Optional[str] = None,
    token_param: Optional[str] = None,
    paged: bool = False,
    identifier_column: bool = False,
) -> Dict[str, Any]:
    """
    Format get_indices_list output as viz-json table (no chart hints - list data).

    ``paged`` adds page hints (pagination, hasNextPage) for a tool that takes page. A
    server token (nextPage) is emitted only with ``token_param``, the argument the next
    call takes.

    Args:
        data: API response with indices array
        page: Current page number (for pagination)
        page_size: Page size (for pagination)
        total: Total number of results (defaults to the rows given)
        table_title: Caller's title; when set, the default title is not used
        token_param: The argument the next call takes for a server token
        paged: Whether to add the pagination hints
        identifier_column: Whether to add the SYMBOL.INDEX_GROUP identifier column

    Returns:
        Dict with 'table' and 'chartHints' (KEY_VALUE)
    """
    # Extract indices array
    indices: List[Dict[str, Any]] = []
    next_page = None
    if isinstance(data, list):
        indices = data
    elif isinstance(data, dict):
        indices = data.get("indices", data.get("data", []))
        next_page = data.get("nextPage")
        if isinstance(indices, dict):
            indices = [indices]

    if not indices:
        return _empty_table_result(table_title or "Indices List", "No indices data available")

    headers = ["Symbol", "Index Name", "Index Group", "Currency"]
    if identifier_column:
        headers.append("Identifier")

    rows = []
    for item in indices:
        if not isinstance(item, dict):
            continue
        row = [
            item.get("symbol", ""),
            item.get("indexName", ""),
            item.get("indexGroup", ""),
            item.get("currency", ""),
        ]
        if identifier_column:
            sym, grp = item.get("symbol"), item.get("indexGroup")
            row.append(f"{sym}.{grp}" if sym and grp else MISSING_VALUE)
        rows.append(row)

    # Pagination metadata
    total_results = total if total is not None else len(indices)
    total_pages = max(1, -(-total_results // max(1, page_size)))  # ceil division

    default_title = f"Indices List (Page {page}/{total_pages}, total results: {total_results})"
    missing_ids = sum(1 for r in rows if identifier_column and r[-1] == MISSING_VALUE)
    if missing_ids and not table_title:
        default_title += (
            f" — identifier not in feed for {missing_ids} row{'s' if missing_ids != 1 else ''}"
        )

    table_viz = {
        "type": "table",
        "title": table_title or default_title,
        "data": {
            "headers": headers,
            "rows": rows
        },
    }
    if paged:
        table_viz["pagination"] = {
            "page": page,
            "pageSize": page_size,
            "totalResults": total_results,
            "totalPages": total_pages,
            "hasNextPage": page < total_pages,
        }

    # A server token is named by the argument the next call takes
    if next_page and token_param:
        table_viz["metadata"] = {"nextPage": next_page, "nextParam": token_param}

    # KEY_VALUE data - reference list
    return with_chart_hints(table_viz, DataCategory.KEY_VALUE)


def format_indices_groups(data: Any) -> Dict[str, Any]:
    """
    Format get_indices_groups output as viz-json table.
    
    Args:
        data: API response with indexGroups array
    
    Returns:
        Dict with 'table' and 'chartHints' (KEY_VALUE)
    """
    # Extract groups array
    groups: List[Dict[str, Any]] = []
    if isinstance(data, list):
        groups = data
    elif isinstance(data, dict):
        groups = data.get("indexGroups", data.get("data", []))
        if isinstance(groups, dict):
            groups = [groups]
    
    if not groups:
        table = {
            "type": "table",
            "title": "Index Groups",
            "data": {
                "headers": ["Message"],
                "rows": [["No index groups data available"]]
            }
        }
        return with_chart_hints(table, DataCategory.KEY_VALUE)
    
    # Curated columns
    headers = ["Group Code", "Description"]
    
    rows = []
    for item in groups:
        if not isinstance(item, dict):
            continue
        rows.append([
            item.get("name", ""),
            item.get("description", "")
        ])
    
    table = {
        "type": "table",
        "title": f"Index Groups ({len(rows)})",
        "data": {
            "headers": headers,
            "rows": rows
        }
    }
    
    # KEY_VALUE data - reference list
    return with_chart_hints(table, DataCategory.KEY_VALUE)
