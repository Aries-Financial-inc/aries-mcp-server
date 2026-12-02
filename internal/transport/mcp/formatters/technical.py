"""Viz-json formatters for technical analysis tools."""

from typing import Any, Dict, List

from ._format_helpers import _fmt_date
from .chart_hints import DataCategory, with_chart_hints

# Bar fields of an indicator response; every other list as long as t is a series.
_BAR_KEYS = {"t", "o", "h", "l", "c", "v"}


def format_technical_indicator(data: Any, indicator: str = "SMA") -> Dict[str, Any]:
    """
    Format get_technical_indicator_data output as viz-json table with chart hints.
    
    Args:
        data: API response with technical indicator data
        indicator: Indicator type (SMA, RSI, MACD, etc.)
    
    Returns:
        Dict with 'table' and 'chartHints' (OHLCV)
    """
    # Extract inner data
    inner_data: Dict[str, Any] = {}
    if isinstance(data, dict):
        inner_data = data.get("data", data)
    
    # Get timestamps
    timestamps = inner_data.get("t", [])
    
    if not timestamps:
        table = {
            "type": "table",
            "title": f"Technical Indicator - {indicator.upper()}",
            "data": {
                "headers": ["Message"],
                "rows": [["No technical indicator data available"]]
            }
        }
        return with_chart_hints(table, DataCategory.KEY_VALUE)
    
    # Get OHLCV data
    opens = inner_data.get("o", [])
    highs = inner_data.get("h", [])
    lows = inner_data.get("l", [])
    closes = inner_data.get("c", [])
    volumes = inner_data.get("v", [])
    
    # Every series the upstream returns, so no key is dropped without a note.
    n = len(timestamps)
    indicator_data: Dict[str, List[Any]] = {
        k: v for k, v in inner_data.items()
        if k not in _BAR_KEYS and isinstance(v, list) and len(v) == n
    }
    
    # Build headers based on available data
    headers = ["Date", "Open", "High", "Low", "Close", "Volume"]
    for key in indicator_data.keys():
        headers.append(key.upper())
    
    rows = []
    for i, ts in enumerate(timestamps):
        date_str = _fmt_date(ts)
        
        # Get OHLCV values safely
        open_val = f"${opens[i]:.2f}" if i < len(opens) else ""
        high_val = f"${highs[i]:.2f}" if i < len(highs) else ""
        low_val = f"${lows[i]:.2f}" if i < len(lows) else ""
        close_val = f"${closes[i]:.2f}" if i < len(closes) else ""
        vol_val = f"{volumes[i]:,}" if i < len(volumes) else ""
        
        row = [date_str, open_val, high_val, low_val, close_val, vol_val]
        
        # Add indicator values
        for key, values in indicator_data.items():
            if i < len(values):
                val = values[i]
                # Format indicator value (0 typically means not calculated yet; null is a gap)
                if val is None or val == 0:
                    row.append("-")
                else:
                    row.append(f"{val:.2f}")
            else:
                row.append("")
        
        rows.append(row)
    
    # The title names the indicator as requested, not the first upstream key.
    indicator_name = indicator.strip()
    
    table = {
        "type": "table",
        "title": f"Technical Indicator - {indicator_name} ({len(rows)})",
        "data": {
            "headers": headers,
            "rows": rows
        }
    }
    
    # OHLCV data with indicator overlay - candlestick/line charts
    return with_chart_hints(table, DataCategory.OHLCV, recommended="line")


def format_aggregate_technical_indicator(data: Any) -> Dict[str, Any]:
    """
    Format get_aggregate_technical_indicator output as viz-json table with chart hints.
    
    Args:
        data: API response with aggregate technical indicator data
    
    Returns:
        Dict with 'table' and 'chartHints' (DISTRIBUTION)
    """
    # Extract inner data
    inner_data: Dict[str, Any] = {}
    if isinstance(data, dict):
        inner_data = data.get("data", data)
    
    technical_analysis = inner_data.get("technicalAnalysis", {})
    trend = inner_data.get("trend", {})
    
    if not technical_analysis and not trend:
        table = {
            "type": "table",
            "title": "Aggregate Technical Indicator",
            "data": {
                "headers": ["Message"],
                "rows": [["No technical indicator data available"]]
            }
        }
        return with_chart_hints(table, DataCategory.KEY_VALUE)
    
    count = technical_analysis.get("count", {})
    signal = technical_analysis.get("signal", "")
    
    # Format signal with capitalization
    signal_display = signal.upper() if signal else ""
    
    # Format trending status
    trending = trend.get("trending")
    trending_display = "Yes" if trending else "No"
    
    # Format ADX
    adx = trend.get("adx")
    adx_display = f"{adx:.2f}" if adx is not None else ""
    
    rows = [
        ["Signal", signal_display],
        ["Buy Signals", str(count.get("buy", 0))],
        ["Neutral Signals", str(count.get("neutral", 0))],
        ["Sell Signals", str(count.get("sell", 0))],
        ["ADX", adx_display],
        ["Trending", trending_display],
    ]
    
    table = {
        "type": "table",
        "title": "Aggregate Technical Indicator",
        "data": {
            "headers": ["Indicator", "Value"],
            "rows": rows
        }
    }
    
    # DISTRIBUTION data - buy/neutral/sell signal counts can be shown as pie
    return with_chart_hints(table, DataCategory.DISTRIBUTION, recommended="pie")


def format_support_resistance(data: Any) -> Dict[str, Any]:
    """
    Format get_support_resistance output as viz-json table.
    
    Args:
        data: API response with support/resistance levels
    
    Returns:
        Dict with 'table' and 'chartHints' (KEY_VALUE)
    """
    # Extract data
    levels: List[float] = []
    if isinstance(data, dict):
        inner_data = data.get("data", data)
        levels = inner_data.get("levels", [])
    elif isinstance(data, list):
        levels = data
    
    if not levels:
        table = {
            "type": "table",
            "title": "Support/Resistance Levels",
            "data": {
                "headers": ["Message"],
                "rows": [["No support/resistance levels available"]]
            }
        }
        return with_chart_hints(table, DataCategory.KEY_VALUE)
    
    # Sort levels from lowest to highest
    sorted_levels = sorted(levels)
    
    headers = ["Level #", "Price Level"]
    
    rows = []
    for i, level in enumerate(sorted_levels, 1):
        rows.append([
            f"Level {i}",
            f"${level:.2f}"
        ])
    
    table = {
        "type": "table",
        "title": f"Support/Resistance Levels ({len(rows)})",
        "data": {
            "headers": headers,
            "rows": rows
        }
    }
    
    # KEY_VALUE data - price levels, no charts
    return with_chart_hints(table, DataCategory.KEY_VALUE)


def format_pattern_recognition(data: Any) -> Dict[str, Any]:
    """
    Format get_pattern_recognition output as viz-json table.

    Args:
        data: API response with pattern recognition data containing points
              with pattern details, entry/exit levels, and price targets.

    Returns:
        Dict with 'table' and 'chartHints' (KEY_VALUE)
    """
    # Extract data
    points: List[Dict[str, Any]] = []
    if isinstance(data, dict):
        inner_data = data.get("data", data)
        points = inner_data.get("points", [])
    elif isinstance(data, list):
        points = data

    if not points:
        table = {
            "type": "table",
            "title": "Pattern Recognition",
            "data": {
                "headers": ["Message"],
                "rows": [["No patterns detected"]],
            },
        }
        return with_chart_hints(table, DataCategory.KEY_VALUE)

    # Get symbol from first item
    symbol = (
        points[0].get("symbol", "Unknown").replace(".US", "")
        if points
        else "Unknown"
    )

    headers = [
        "Pattern",
        "Type",
        "Status",
        "Start Price",
        "End Price",
        "Entry",
        "Stop Loss",
        "Target 1",
        "Target 2",
    ]

    rows = []
    for item in points:
        if not isinstance(item, dict):
            continue

        pattern_type = item.get("patterntype", "")
        status = item.get("status", "")

        start_price = item.get("start_price", 0)
        end_price = item.get("end_price", 0)
        entry = item.get("entry", 0)
        stoploss = item.get("stoploss", 0)
        profit1 = item.get("profit1", 0)
        profit2 = item.get("profit2", 0)

        rows.append([
            item.get("patternname", "").title(),
            pattern_type.capitalize() if pattern_type else "",
            status.capitalize() if status else "",
            f"${start_price:,.2f}" if start_price else "-",
            f"${end_price:,.2f}" if end_price else "-",
            f"${entry:,.2f}" if entry else "-",
            f"${stoploss:,.2f}" if stoploss else "-",
            f"${profit1:,.2f}" if profit1 else "-",
            f"${profit2:,.2f}" if profit2 else "-",
        ])

    table = {
        "type": "table",
        "title": f"Pattern Recognition - {symbol} ({len(rows)})",
        "data": {
            "headers": headers,
            "rows": rows,
        },
    }

    # KEY_VALUE/event data - pattern list, no charts
    return with_chart_hints(table, DataCategory.KEY_VALUE)
