"""Viz-JSON formatters for equity-related tools.

This module provides formatters for top gainers, losers, most active stocks,
sector analysis, and options gainers.
"""

from typing import Any, Dict, List, Optional

from internal.domain.sector_taxonomy import canonical_label
from internal.transport.mcp.formatters._format_helpers import _fmt_dollar
from internal.transport.mcp.formatters.chart_hints import (
    DataCategory,
    with_chart_hints,
)

# Same gap marker the other market formatters use for a value the feed did not send.
MISSING_VALUE = "—"

_STOCK_HEADERS = ["Symbol", "Type", "Sector", "Change", "Change %", "Last Price", "Previous Close", "Volume"]

_OPTIONS_HEADERS = [
    "Symbol", "Underlying", "Type", "Strike", "Expiry",
    "Volume", "Open Interest", "Last Price", "Change", "Change %",
    "Bid", "Ask", "IV",
]


def _blank_as_na(value: Any) -> str:
    """A missing, null or blank feed field reads as not in feed, never as None."""
    if value is None or str(value).strip() == "":
        return "n/a (not in feed)"
    return str(value)


def _format_stock_row(stock: Dict[str, Any]) -> List[str]:
    """Build a single row for the stock schema."""
    change_pct = stock.get("changePercent")
    volume = stock.get("volume")
    return [
        str(stock.get("symbol", "")),
        _blank_as_na(stock.get("type")),
        _blank_as_na(canonical_label(stock.get("sector"))),
        _fmt_dollar(stock.get("change")),
        f"{change_pct:.2f}%" if change_pct is not None else "",
        _fmt_dollar(stock.get("lastPrice")),
        _fmt_dollar(stock.get("previousClose")),
        f"{volume:,}" if volume is not None else "",
    ]


def _format_options_row(option: Dict[str, Any], oi_all_zero: bool = False) -> List[str]:
    """Build a single row for the options schema."""
    opt_type = option.get("type", "")
    if opt_type == "C":
        opt_type = "Call"
    elif opt_type == "P":
        opt_type = "Put"

    change_pct = option.get("changePercent")
    volume = option.get("volume")
    open_interest = option.get("openInterest")
    if oi_all_zero:
        oi_cell = MISSING_VALUE
    else:
        oi_cell = f"{open_interest:,}" if open_interest is not None else ""
    return [
        str(option.get("symbol", "")),
        str(option.get("underlyingSymbol", "")),
        str(opt_type),
        _fmt_dollar(option.get("strike")),
        str(option.get("expiry", "")),
        f"{volume:,}" if volume is not None else "",
        oi_cell,
        _fmt_dollar(option.get("lastPrice")),
        _fmt_dollar(option.get("change")),
        MISSING_VALUE if change_pct is None else f"{change_pct:.2f}%",
        _fmt_dollar(option.get("bid")),
        _fmt_dollar(option.get("ask")),
        str(option.get("impliedVolatility", "")),
    ]


def _format_stock_list(
    stocks: List[Dict[str, Any]],
    title: str,
    table_title: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Internal helper to format a list of stocks to viz-json table format.

    Args:
        stocks: List of stock dictionaries
        title: Title for the table
        table_title: Caller's title, used in place of ``title`` when set

    Returns:
        Dict with 'table' and 'chartHints' for comparison charts
    """
    if not stocks:
        table = {
            "type": "table",
            "title": table_title or title,
            "data": {
                "headers": ["Message"],
                "rows": [["No data available"]]
            }
        }
        return with_chart_hints(table, DataCategory.KEY_VALUE)

    headers = _STOCK_HEADERS
    rows = [_format_stock_row(stock) for stock in stocks]

    table = {
        "type": "table",
        "title": table_title or f"{title} ({len(stocks)})",
        "data": {
            "headers": headers,
            "rows": rows
        }
    }

    # Stock lists are comparison data - can use bar charts
    return with_chart_hints(table, DataCategory.COMPARISON, recommended="bar")


def _format_options_list(options: List[Dict[str, Any]], title: str) -> Dict[str, Any]:
    """
    Internal helper to format a list of options to viz-json table format.

    A feed that sends no open interest (every row 0) or no change % says so in
    the title, and the cell reads as a gap rather than a zero.

    Args:
        options: List of option dictionaries
        title: Title for the table

    Returns:
        Dict with 'table' and 'chartHints' for comparison charts
    """
    if not options:
        table = {
            "type": "table",
            "title": title,
            "data": {
                "headers": ["Message"],
                "rows": [["No data available"]]
            }
        }
        return with_chart_hints(table, DataCategory.KEY_VALUE)

    headers = _OPTIONS_HEADERS
    oi_all_zero = all(o.get("openInterest") in (None, 0, 0.0) for o in options)
    chg_all_absent = all(o.get("changePercent") is None for o in options)
    notes = ""
    if oi_all_zero:
        notes += " — open interest not in feed (every row 0)"
    if chg_all_absent:
        notes += " — change % not in feed"
    rows = [_format_options_row(option, oi_all_zero) for option in options]

    table = {
        "type": "table",
        "title": f"{title} ({len(options)}){notes}",
        "data": {
            "headers": headers,
            "rows": rows
        }
    }

    return with_chart_hints(table, DataCategory.COMPARISON, recommended="bar")


def _merged_label_notices(sectors: List[Dict[str, Any]]) -> List[str]:
    """Say when distinct upstream labels share one canonical label. Rows are never merged."""
    raw_by_label: Dict[str, set] = {}
    for s in sectors:
        label = canonical_label(s.get("sector"))
        raw_by_label.setdefault(label, set()).add(str(s.get("sector", "")))
    notices = []
    for label, raws in raw_by_label.items():
        if label and len(raws) > 1:
            count = "Two" if len(raws) == 2 else str(len(raws))
            notices.append(
                f"{count} upstream labels map to {label}. Values are upstream's and are not combined."
            )
    return notices


def format_top_gainers(data: Any, table_title: Optional[str] = None) -> Dict[str, Any]:
    """
    Format top gainers response to viz-json table format.

    Args:
        data: API response (list or dict with data field)
        table_title: Title to use in place of the default

    Returns:
        Dict with 'table' and 'chartHints' for comparison charts
    """
    stocks = []
    if isinstance(data, list):
        stocks = data
    elif isinstance(data, dict) and "data" in data:
        stocks = data.get("data", [])

    return _format_stock_list(stocks, "Top Gainers", table_title)


def format_top_losers(data: Any, table_title: Optional[str] = None) -> Dict[str, Any]:
    """
    Format top losers response to viz-json table format.

    Args:
        data: API response (list or dict with data field)
        table_title: Title to use in place of the default

    Returns:
        Dict with 'table' and 'chartHints' for comparison charts
    """
    stocks = []
    if isinstance(data, list):
        stocks = data
    elif isinstance(data, dict) and "data" in data:
        stocks = data.get("data", [])

    return _format_stock_list(stocks, "Top Losers", table_title)


def format_most_active(data: Any, table_title: Optional[str] = None) -> Dict[str, Any]:
    """
    Format most active stocks response to viz-json table format.

    Args:
        data: API response (list or dict with data field)
        table_title: Title to use in place of the default

    Returns:
        Dict with 'table' and 'chartHints' for comparison charts
    """
    stocks = []
    if isinstance(data, list):
        stocks = data
    elif isinstance(data, dict) and "data" in data:
        stocks = data.get("data", [])

    return _format_stock_list(stocks, "Most Active Stocks", table_title)


def format_sector_wise_change(data: Any) -> Dict[str, Any]:
    """
    Format sector-wise change response to viz-json table format.

    Sector data is distribution data - can be shown as pie/bar charts.
    Labels are canonicalised for display; rows are never merged. When two
    upstream labels share a canonical label, a notice says so.

    Args:
        data: API response (list or dict with data field)

    Returns:
        Dict with 'table' and 'chartHints' for distribution charts
    """
    sectors = []
    if isinstance(data, list):
        sectors = data
    elif isinstance(data, dict) and "data" in data:
        sectors = data.get("data", [])

    # Sort by average change
    if sectors and isinstance(sectors[0], dict):
        sectors = sorted(sectors, key=lambda x: x.get("avgChange", 0), reverse=True)

    if not sectors:
        table = {
            "type": "table",
            "title": "Sector Wise Change",
            "data": {
                "headers": ["Message"],
                "rows": [["No sector data available"]]
            }
        }
        return with_chart_hints(table, DataCategory.KEY_VALUE)

    headers = ["Sector", "Avg Change %"]
    rows = []
    for sector in sectors:
        avg_change = sector.get("avgChange")
        rows.append([
            canonical_label(sector.get("sector")),
            f"{avg_change:.2f}%" if avg_change is not None else "",
        ])

    table = {
        "type": "table",
        "title": f"Sector Wise Change ({len(sectors)})",
        "data": {
            "headers": headers,
            "rows": rows
        }
    }

    # Sector data is distribution - can use pie/bar charts
    result = with_chart_hints(table, DataCategory.DISTRIBUTION, recommended="bar")
    merged = _merged_label_notices(sectors)
    if merged:
        result["notice"] = " ".join(merged)
    return result


def format_top_options_gainers(data: Any) -> Dict[str, Any]:
    """
    Format top options gainers response to viz-json table format.

    Args:
        data: API response (list or dict with data field)

    Returns:
        Dict with 'table' and 'chartHints' for comparison charts
    """
    options = []
    if isinstance(data, list):
        options = data
    elif isinstance(data, dict) and "data" in data:
        options = data.get("data", [])

    return _format_options_list(options, "Top Options Gainers Stocks")


def format_top_volume_options(data: Any, title: str) -> Dict[str, Any]:
    """
    Format top volume options response to viz-json table format.

    Args:
        data: API response
        title: Title for the table

    Returns:
        Dict with 'table' and 'chartHints' for comparison charts
    """
    options = []
    if isinstance(data, list):
        options = data
    elif isinstance(data, dict) and "data" in data:
        options = data.get("data", [])

    return _format_options_list(options, title)


def format_sector_tickers(data: Any, sector: str) -> Dict[str, Any]:
    """
    Format sector tickers response to viz-json table format.

    Args:
        data: API response
        sector: The sector name

    Returns:
        Dict with 'table' and 'chartHints' for comparison charts
    """
    tickers = []
    if isinstance(data, list):
        tickers = data
    elif isinstance(data, dict) and "data" in data:
        tickers = data.get("data", [])

    return _format_stock_list(tickers, f"Sector Tickers ({sector})")
