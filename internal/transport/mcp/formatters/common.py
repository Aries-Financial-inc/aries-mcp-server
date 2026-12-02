"""Viz-JSON conversion utilities.

Converts API responses to visualization-friendly JSON formats.
"""

import json
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from ._format_helpers import _fmt_dollar, _fmt_int, _fmt_pct


def convert_quote_to_viz_json(data: Dict[str, Any]) -> Dict[str, Any]:
    """
    Convert quote response to viz-json table format.
    
    Handles quote API response structure:
    {"s": "ok", "d": [{"s": "AAPL", "n": "Apple Inc", "v": {...quote values...}}]}
    """
    if data is None or not isinstance(data, dict):
        return {
            "type": "table",
            "title": "Quotes",
            "data": {
                "headers": ["Message"],
                "rows": [["No quote data available"]]
            }
        }
    
    if data.get("s") != "ok":
        return {
            "type": "table",
            "title": "Quotes",
            "data": {
                "headers": ["Error"],
                "rows": [[data.get("s", "Unknown error")]]
            }
        }
    
    quotes = data.get("d", [])
    if not quotes:
        return {
            "type": "table",
            "title": "Quotes",
            "data": {
                "headers": ["Message"],
                "rows": [["No quotes found"]]
            }
        }
    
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
    
    return {
        "type": "table",
        "title": f"Quotes ({len(rows)})",
        "data": {
            "headers": headers,
            "rows": rows
        }
    }


def convert_historical_bars_to_candlestick_viz_json(
    data: Dict[str, Any],
    symbol: str,
    resolution: str
) -> Dict[str, Any]:
    """Convert historical bars API response to viz-json candlestick chart format."""
    if data is None or not isinstance(data, dict):
        return {
            "type": "chart",
            "chartType": "candlestick",
            "symbol": symbol,
            "title": f"{symbol} - Historical Bars",
            "error": "No data available",
            "data": []
        }
    
    status = data.get("s", "")
    if status != "ok":
        return {
            "type": "chart",
            "chartType": "candlestick",
            "symbol": symbol,
            "title": f"{symbol} - Historical Bars",
            "error": status if status else "Unknown error",
            "data": []
        }
    
    timestamps = data.get("t", [])
    opens = data.get("o", [])
    highs = data.get("h", [])
    lows = data.get("l", [])
    closes = data.get("c", [])
    volumes = data.get("v", [])
    
    if not timestamps:
        return {
            "type": "chart",
            "chartType": "candlestick",
            "symbol": symbol,
            "title": f"{symbol} - Historical Bars",
            "error": "No bar data in response",
            "data": []
        }
    
    if resolution.upper() in ["D", "W", "M"]:
        time_format = "%Y-%m-%d"
        resolution_label = {"D": "Daily", "W": "Weekly", "M": "Monthly"}.get(
            resolution.upper(), resolution
        )
    else:
        time_format = "%Y-%m-%d %H:%M"
        resolution_label = f"{resolution}min"
    
    candlestick_data = []
    num_bars = len(timestamps)
    
    for i in range(num_bars):
        try:
            ts = timestamps[i]
            time_str = datetime.fromtimestamp(ts, tz=timezone.utc).strftime(time_format)
            
            bar = {
                "time": time_str,
                "open": opens[i] if i < len(opens) else None,
                "high": highs[i] if i < len(highs) else None,
                "low": lows[i] if i < len(lows) else None,
                "close": closes[i] if i < len(closes) else None,
            }
            
            if volumes and i < len(volumes):
                bar["volume"] = volumes[i]
            
            candlestick_data.append(bar)
        except (ValueError, TypeError, OSError):
            continue
    
    return {
        "type": "chart",
        "chartType": "candlestick",
        "symbol": symbol,
        "title": f"{symbol} - Historical Bars ({resolution_label})",
        "data": candlestick_data
    }


def convert_symbol_info_to_viz_json(data: Dict[str, Any]) -> Dict[str, Any]:
    """Convert symbol information response to viz-json table format."""
    if data is None or not isinstance(data, dict) or len(data) == 0:
        return {
            "type": "table",
            "title": "Symbol Information",
            "data": {
                "headers": ["Message"],
                "rows": [["No symbol information available"]]
            }
        }
    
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
    
    return {
        "type": "table",
        "title": f"Symbol Information ({symbol})",
        "data": {
            "headers": headers,
            "rows": [row]
        }
    }


def convert_to_table_format(
    data: Any,
    title: str,
    default_headers: Optional[List[str]] = None
) -> Dict[str, Any]:
    """
    Convert API response data to viz-json table format.
    
    Args:
        data: The response data (dict, list, or other)
        title: Title for the table
        default_headers: Optional list of headers if data structure is known
    
    Returns:
        Dictionary in viz-json table format
    """
    if data is None or (isinstance(data, (list, dict)) and len(data) == 0):
        return {
            "type": "table",
            "title": title,
            "data": {
                "headers": ["Message"],
                "rows": [["No data available"]]
            }
        }
    
    # Handle list of objects
    if isinstance(data, list) and len(data) > 0:
        if isinstance(data[0], dict):
            if default_headers:
                headers = default_headers
            else:
                headers = list(data[0].keys())
            
            rows = []
            for item in data:
                if not isinstance(item, dict):
                    continue
                row = []
                for header in headers:
                    value = item.get(header, "")
                    if value is None:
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
            
            if rows:
                return {
                    "type": "table",
                    "title": f"{title} ({len(rows)})",
                    "data": {
                        "headers": headers,
                        "rows": rows
                    }
                }
        else:
            return {
                "type": "table",
                "title": f"{title} ({len(data)})",
                "data": {
                    "headers": ["Value"],
                    "rows": [[str(item)] for item in data]
                }
            }
    
    # Handle dict with array field
    if isinstance(data, dict):
        array_fields = [
            "data", "items", "results", "accounts", "orders",
            "positions", "articles", "symbols", "watchlist"
        ]
        for field in array_fields:
            if field in data and isinstance(data[field], list):
                array_data = data[field]
                if len(array_data) == 0:
                    return {
                        "type": "table",
                        "title": title,
                        "data": {
                            "headers": ["Message"],
                            "rows": [["No data available"]]
                        }
                    }
                if isinstance(array_data[0], dict):
                    if default_headers:
                        headers = default_headers
                    else:
                        headers = list(array_data[0].keys())
                    
                    rows = []
                    for item in array_data:
                        if not isinstance(item, dict):
                            continue
                        row = []
                        for header in headers:
                            value = item.get(header, "")
                            if value is None:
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
                    
                    if rows:
                        count = len(rows)
                        if "total" in data:
                            count = data.get("total", count)
                        
                        return {
                            "type": "table",
                            "title": f"{title} ({count})",
                            "data": {
                                "headers": headers,
                                "rows": rows
                            }
                        }
                break
        
        # Handle single dict as key-value pairs
        headers = list(data.keys())
        row = []
        for key in headers:
            value = data[key]
            if value is None:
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
        
        return {
            "type": "table",
            "title": title,
            "data": {
                "headers": headers,
                "rows": [row]
            }
        }
    
    # Fallback for primitive types
    return {
        "type": "table",
        "title": title,
        "data": {
            "headers": ["Value"],
            "rows": [[str(data)]]
        }
    }
