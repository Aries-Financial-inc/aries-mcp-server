"""Viz-json formatters for market tools."""

from datetime import datetime
from typing import Any, Dict, List, Optional

from ._format_helpers import US_EASTERN, _fmt_date, _fmt_datetime_et, _fmt_dollar, _fmt_int
from .chart_hints import DataCategory, with_chart_hints


def _as_of_et(timestamp: Any) -> str:
    """Unix seconds as ISO-8601 in America/New_York; '' when absent or zero."""
    if not timestamp:
        return ""
    try:
        return datetime.fromtimestamp(int(timestamp), tz=US_EASTERN).isoformat()
    except (TypeError, ValueError, OverflowError, OSError):
        return ""


# Upstream marketCap is a count of USD millions (Nanex packs it as a 32-bit int,
# "in Millions, in $"), so a real value lies in (0, 2^31). 0 means upstream had
# none (AAPL on prod, 2026-09-23); 7x2^32 (AAPL) was served too, and 8x2^32
# (AMZN) on the earnings calendar, which reads the same field. Both are
# impossible: a blank cell is honest, a fabricated cap is not.
_MARKET_CAP_MILLIONS_LIMIT = 2 ** 31


def _market_cap_dollars(value: Any) -> Optional[float]:
    """Upstream ``marketCap`` (USD millions) in dollars; None when impossible."""
    try:
        millions = float(value)
    except (TypeError, ValueError):
        return None
    if not 0 < millions < _MARKET_CAP_MILLIONS_LIMIT:
        return None
    return millions * 1e6


def format_market_status(data: Any) -> Dict[str, Any]:
    """
    Format get_market_status output as viz-json table.

    Upstream serves an empty provider reply as a zero-value 200 (``timestamp``
    0, ``session`` "", ``isOpen`` false) and caches it. That is no reading, so
    it gets the no-data table rather than "Closed": a closed market still
    carries the reading's timestamp.
    
    Args:
        data: API response with market status data
    
    Returns:
        Dict with 'table' and 'chartHints' (KEY_VALUE)
    """
    if not data or not isinstance(data, dict) or (not data.get("timestamp") and not data.get("session")):
        table = {
            "type": "table",
            "title": "Market Status",
            "data": {
                "headers": ["Message"],
                "rows": [["No market status data available"]]
            }
        }
        return with_chart_hints(table, DataCategory.KEY_VALUE)
    
    exchange = data.get("exchange", "Unknown")
    is_open = "Open" if data.get("isOpen") else "Closed"

    headers = ["Exchange", "Status", "Session", "Timezone", "Timestamp", "As Of (ET)"]
    row = [
        exchange,
        is_open,
        data.get("session", ""),
        data.get("timezone", ""),
        data.get("timestamp", ""),
        _as_of_et(data.get("timestamp")),
    ]
    # Upstream sends ``holiday`` (omitempty) only on a market holiday.
    if data.get("holiday"):
        headers.append("Holiday")
        row.append(data["holiday"])

    table = {
        "type": "table",
        "title": f"Market Status - {exchange}",
        "data": {
            "headers": headers,
            "rows": [row]
        }
    }
    
    return with_chart_hints(table, DataCategory.KEY_VALUE)


def format_market_holidays(data: Any) -> Dict[str, Any]:
    """
    Format get_market_holidays output as viz-json table.
    
    Args:
        data: API response with holidays array
    
    Returns:
        Dict with 'table' and 'chartHints' (KEY_VALUE)
    """
    # Extract holidays array
    holidays: List[Dict[str, Any]] = []
    if isinstance(data, list):
        holidays = data
    elif isinstance(data, dict):
        holidays = data.get("holidays", data.get("data", []))
        if isinstance(holidays, dict):
            holidays = [holidays]
    
    if not holidays:
        table = {
            "type": "table",
            "title": "Market Holidays",
            "data": {
                "headers": ["Message"],
                "rows": [["No holiday data available"]]
            }
        }
        return with_chart_hints(table, DataCategory.KEY_VALUE)
    
    # Curated columns
    headers = ["Date", "Event", "Trading Hours"]
    
    rows = []
    for h in holidays:
        if not isinstance(h, dict):
            continue
        trading_hour = h.get("tradingHour", "")
        rows.append([
            _fmt_date(h.get("atDate")),
            h.get("eventName", ""),
            trading_hour if trading_hour else "Closed"
        ])
    
    table = {
        "type": "table",
        "title": f"Market Holidays ({len(rows)})",
        "data": {
            "headers": headers,
            "rows": rows
        }
    }
    
    return with_chart_hints(table, DataCategory.KEY_VALUE)


def format_net_inflow(data: Any) -> Dict[str, Any]:
    """
    Format get_net_inflow output as viz-json table with chart hints.
    
    Args:
        data: API response with net inflow data
    
    Returns:
        Dict with 'table' and 'chartHints' (COMPARISON - NASDAQ vs NYSE)
    """
    # Extract inflow data
    inflow: Dict[str, Any] = {}
    if isinstance(data, dict):
        inflow = data.get("data", data)
    
    if not inflow:
        table = {
            "type": "table",
            "title": "Net Inflow",
            "data": {
                "headers": ["Message"],
                "rows": [["No net inflow data available"]]
            }
        }
        return with_chart_hints(table, DataCategory.KEY_VALUE)
    
    table = {
        "type": "table",
        "title": "Net Inflow",
        "data": {
            "headers": [
                "NASDAQ Net Inflow", "NYSE Net Inflow",
                "NASDAQ Trade Count", "NYSE Trade Count", "Timestamp"
            ],
            "rows": [[
                f"${inflow.get('nasdaqNetInflow', 0):,.2f}",
                f"${inflow.get('nyseNetInflow', 0):,.2f}",
                f"{inflow.get('nasdaqTradeCount', 0):,}",
                f"{inflow.get('nyseTradeCount', 0):,}",
                _fmt_datetime_et(inflow.get("timestamp"))
            ]]
        }
    }
    
    # COMPARISON data - NASDAQ vs NYSE comparison
    return with_chart_hints(table, DataCategory.COMPARISON, recommended="bar")


def format_market_breadth(data: Any) -> Dict[str, Any]:
    """
    Format get_market_breadth output as viz-json table with chart hints.
    
    Args:
        data: API response with market breadth data
    
    Returns:
        Dict with 'table' and 'chartHints' (DISTRIBUTION - advancers/decliners)
    """
    # Extract breadth data
    breadth: Dict[str, Any] = {}
    if isinstance(data, dict):
        breadth = data.get("data", data)
    
    if not breadth:
        table = {
            "type": "table",
            "title": "Market Breadth",
            "data": {
                "headers": ["Message"],
                "rows": [["No market breadth data available"]]
            }
        }
        return with_chart_hints(table, DataCategory.KEY_VALUE)
    
    table = {
        "type": "table",
        "title": "Market Breadth",
        "data": {
            "headers": [
                "Advancers", "Decliners", "Unchanged", "Total Symbols",
                "Advancers %", "Decliners %", "A/D Ratio", "Timestamp"
            ],
            "rows": [[
                _fmt_int(breadth.get("advancers")),
                _fmt_int(breadth.get("decliners")),
                _fmt_int(breadth.get("unchanged")),
                _fmt_int(breadth.get("totalSymbols")),
                f"{breadth.get('advancersPercent', 0):.2f}%",
                f"{breadth.get('declinersPercent', 0):.2f}%",
                f"{breadth.get('advanceDeclineRatio', 0):.2f}",
                _fmt_datetime_et(breadth.get("timestamp"))
            ]]
        }
    }
    
    # DISTRIBUTION data - advancers/decliners/unchanged distribution
    return with_chart_hints(table, DataCategory.DISTRIBUTION, recommended="pie")


def format_search_symbols(data: Any) -> Dict[str, Any]:
    """
    Format search_symbols output as viz-json table.
    
    Args:
        data: API response (list of symbol results)
    
    Returns:
        Dict with 'table' and 'chartHints' (KEY_VALUE)
    """
    # Extract symbols array
    symbols: List[Dict[str, Any]] = []
    if isinstance(data, list):
        symbols = data
    elif isinstance(data, dict):
        symbols = data.get("data", data.get("results", []))
        if isinstance(symbols, dict):
            symbols = [symbols]
    
    if not symbols:
        table = {
            "type": "table",
            "title": "Symbol Search Results",
            "data": {
                "headers": ["Message"],
                "rows": [["No symbols found"]]
            }
        }
        return with_chart_hints(table, DataCategory.KEY_VALUE)
    
    # Curated columns
    headers = ["Symbol", "Description", "Type", "Exchange"]
    
    rows = []
    for item in symbols:
        if not isinstance(item, dict):
            continue
        rows.append([
            item.get("symbol", ""),
            item.get("description", ""),
            item.get("type", ""),
            item.get("tag", "")
        ])
    
    table = {
        "type": "table",
        "title": f"Symbol Search Results ({len(rows)})",
        "data": {
            "headers": headers,
            "rows": rows
        }
    }
    
    return with_chart_hints(table, DataCategory.KEY_VALUE)


def format_equity_details(data: Any) -> Dict[str, Any]:
    """
    Format get_equity_details output as viz-json table with chart hints.
    
    Args:
        data: API response with equity details
    
    Returns:
        Dict with 'table' and 'chartHints' (COMPARISON)
    """
    # Extract items array
    items: List[Dict[str, Any]] = []
    if isinstance(data, list):
        items = data
    elif isinstance(data, dict):
        items = data.get("data", data.get("items", []))
        if isinstance(items, dict):
            items = [items]
    
    if not items:
        table = {
            "type": "table",
            "title": "Equity Details",
            "data": {
                "headers": ["Message"],
                "rows": [["No equity data available"]]
            }
        }
        return with_chart_hints(table, DataCategory.KEY_VALUE)
    
    # Curated columns
    headers = [
        "Symbol", "Name", "Last Price", "Change", "Open", "High", "Low",
        "Volume", "Market Cap", "P/E", "EPS (Diluted)", "52W High", "52W Low",
        "Bid", "Ask", "Spread", "Dividend",
    ]

    rows = []
    for item in items:
        if not isinstance(item, dict):
            continue

        net_change = item.get("netChange")
        close_price = item.get("closePrice")
        if net_change is not None and close_price:
            pct = (net_change / close_price) * 100
            sign = "+" if net_change >= 0 else "-"
            change_str = f"{sign}${abs(net_change):,.2f} ({pct:+.2f}%)"
        elif net_change is not None:
            sign = "+" if net_change >= 0 else "-"
            change_str = f"{sign}${abs(net_change):,.2f}"
        else:
            change_str = ""

        # Upstream sends marketCap in USD millions; an impossible value is blanked.
        mc_str = _fmt_dollar(_market_cap_dollars(item.get("marketCap")))

        volume = item.get("totalVolume")
        vol_str = f"{volume:,}" if volume is not None else ""

        rows.append([
            item.get("symbol", ""),
            item.get("name", ""),
            _fmt_dollar(item.get("lastPrice")),
            change_str,
            _fmt_dollar(item.get("openPrice")),
            _fmt_dollar(item.get("highPrice")),
            _fmt_dollar(item.get("lowPrice")),
            vol_str,
            mc_str,
            f"{item.get('PE', 0):.2f}" if item.get("PE") is not None else "",
            _fmt_dollar(item.get("EPSDiluted")),
            _fmt_dollar(item.get("high52WeekPrice")),
            _fmt_dollar(item.get("low52WeekPrice")),
            _fmt_dollar(item.get("bidPrice")),
            _fmt_dollar(item.get("askPrice")),
            _fmt_dollar(item.get("spread")),
            _fmt_dollar(item.get("dividend")),
        ])
    
    table = {
        "type": "table",
        "title": f"Equity Details ({len(rows)})",
        "data": {
            "headers": headers,
            "rows": rows
        }
    }
    
    # COMPARISON data - multiple equities comparison
    return with_chart_hints(table, DataCategory.COMPARISON, recommended="bar")


# search_web disabled — this formatter had no other caller.
# def format_web_search_results(results: List[Dict[str, Any]]) -> Dict[str, Any]:
#     """
#     Format web search results to viz-json table format.
#
#     Web search results are key-value data with no chart compatibility.
#
#     Args:
#         results: List of search result dictionaries
#
#     Returns:
#         Dict with 'table' and 'chartHints' (None for key-value data)
#     """
#     if not results:
#         table = {
#             "type": "table",
#             "title": "Web Search Results",
#             "data": {
#                 "headers": ["Message"],
#                 "rows": [["No search results found"]]
#             }
#         }
#         return with_chart_hints(table, DataCategory.KEY_VALUE)
#
#     headers = ["Title", "URL", "Content", "Score"]
#     rows = []
#
#     for result in results:
#         content = result.get("content", "")
#         # Truncate long content
#         if len(content) > 150:
#             content = content[:150] + "..."
#
#         rows.append([
#             result.get("title", ""),
#             result.get("url", ""),
#             content,
#             f"{result.get('score', 0):.2f}"
#         ])
#
#     table = {
#         "type": "table",
#         "title": f"Web Search Results ({len(results)})",
#         "data": {
#             "headers": headers,
#             "rows": rows
#         }
#     }
#
#     return with_chart_hints(table, DataCategory.KEY_VALUE)


def format_analyst_ratings(data: Any) -> Dict[str, Any]:
    """
    Format analyst ratings response to viz-json table format.
    
    Analyst ratings can be shown as comparison charts.
    
    Args:
        data: API response (list or dict with ratings)
    
    Returns:
        Dict with 'table' and 'chartHints' for comparison charts
    """
    ratings = []
    if isinstance(data, list):
        ratings = data
    elif isinstance(data, dict):
        ratings = data.get("data", data.get("ratings", data.get("items", [])))
        if isinstance(ratings, dict):
            ratings = [ratings]
    
    if not ratings:
        table = {
            "type": "table",
            "title": "Analyst Ratings",
            "data": {
                "headers": ["Message"],
                "rows": [["No analyst ratings found"]]
            }
        }
        return with_chart_hints(table, DataCategory.KEY_VALUE)
    
    # Curated columns (same layout as main; Action (Company) is column 4)
    headers = ["Date", "Ticker", "Name", "Action (PT)", "Action (Company)",
               "Current Rating", "Prior Rating", "PT Current", "PT Prior",
               "Analyst", "Analyst Name", "Importance"]

    rows = []
    for rating in ratings:
        if not isinstance(rating, dict):
            continue
        rows.append([
            _fmt_date(rating.get("date")),
            str(rating.get("ticker", "")),
            str(rating.get("name", "")),
            str(rating.get("action_pt", "")),
            str(rating.get("action_company", "")),
            str(rating.get("rating_current", "")),
            str(rating.get("rating_prior", "")),
            _fmt_dollar(rating.get("pt_current")),
            _fmt_dollar(rating.get("pt_prior")),
            str(rating.get("analyst", "")),
            str(rating.get("analyst_name", "")),
            str(rating.get("importance", "")),
        ])
    
    table = {
        "type": "table",
        "title": f"Analyst Ratings ({len(ratings)})",
        "data": {
            "headers": headers,
            "rows": rows
        }
    }
    
    # Analyst ratings are comparison data
    return with_chart_hints(table, DataCategory.COMPARISON, recommended="bar")