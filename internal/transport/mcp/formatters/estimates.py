"""Viz-json formatters for estimates tools."""

import json
from typing import Any, Dict, List

from ._format_helpers import _fmt_date, _fmt_dollar, _fmt_int, _fmt_year
from .chart_hints import DataCategory, with_chart_hints


def format_price_target(data: Any) -> Dict[str, Any]:
    """
    Format get_price_target output as viz-json table with chart hints.
    
    Args:
        data: API response with price target data
    
    Returns:
        Dict with 'table' and 'chartHints' (COMPARISON)
    """
    if not data or not isinstance(data, dict):
        table = {
            "type": "table",
            "title": "Price Target",
            "data": {
                "headers": ["Message"],
                "rows": [["No price target data available"]]
            }
        }
        return with_chart_hints(table, DataCategory.KEY_VALUE)
    
    symbol = data.get("symbol", "Unknown")
    
    table = {
        "type": "table",
        "title": f"Price Target - {symbol}",
        "data": {
            "headers": ["Target High", "Target Low", "Target Mean", "Target Median", "# Analysts", "Last Updated"],
            "rows": [[
                _fmt_dollar(data.get("targetHigh")),
                _fmt_dollar(data.get("targetLow")),
                _fmt_dollar(data.get("targetMean")),
                _fmt_dollar(data.get("targetMedian")),
                _fmt_int(data.get("numberAnalysts")),
                _fmt_date(data.get("lastUpdated"))
            ]]
        }
    }
    
    # COMPARISON data - can show high/low/mean/median as bar chart
    return with_chart_hints(table, DataCategory.COMPARISON, recommended="bar")


def _format_large_number(value: Any) -> str:
    """Format large numbers with B/M/K suffixes for readability."""
    if value is None or value == "":
        return ""
    try:
        num = float(value)
        if abs(num) >= 1_000_000_000:
            return f"${num / 1_000_000_000:.2f}B"
        elif abs(num) >= 1_000_000:
            return f"${num / 1_000_000:.2f}M"
        elif abs(num) >= 1_000:
            return f"${num / 1_000:.2f}K"
        else:
            return f"${num:.2f}"
    except (ValueError, TypeError):
        return str(value)


def format_revenue_estimate(data: Any) -> Dict[str, Any]:
    """
    Format get_revenue_estimate output as viz-json table with chart hints.

    Args:
        data: API response with revenue estimates

    Returns:
        Dict with 'table' and 'chartHints' (TIME_SERIES)
    """
    # Extract data
    items: List[Dict[str, Any]] = []
    symbol = "Unknown"
    freq = ""

    if isinstance(data, dict):
        inner_data = data.get("revenueEstimates", data.get("data", data))
        items = inner_data.get("data", [])
        symbol = inner_data.get("symbol", "Unknown")
        freq = inner_data.get("freq", "")
    elif isinstance(data, list):
        items = data
    
    if not items:
        table = {
            "type": "table",
            "title": f"Revenue Estimate - {symbol}",
            "data": {
                "headers": ["Message"],
                "rows": [["No revenue estimate data available"]]
            }
        }
        return with_chart_hints(table, DataCategory.KEY_VALUE)
    
    headers = ["Period", "Year", "Quarter", "Revenue Avg", "Revenue High", "Revenue Low", "# Analysts"]
    
    rows = []
    for item in items:
        if not isinstance(item, dict):
            continue
        rows.append([
            item.get("period", ""),
            _fmt_year(item.get("year")),
            f"Q{item.get('quarter', '')}" if item.get("quarter") else "",
            _format_large_number(item.get("revenueAvg")),
            _format_large_number(item.get("revenueHigh")),
            _format_large_number(item.get("revenueLow")),
            _fmt_int(item.get("numberAnalysts"))
        ])
    
    freq_label = f" ({freq})" if freq else ""
    table = {
        "type": "table",
        "title": f"Revenue Estimate - {symbol}{freq_label} ({len(rows)})",
        "data": {
            "headers": headers,
            "rows": rows
        }
    }
    
    # TIME_SERIES data - revenue estimates over periods
    return with_chart_hints(table, DataCategory.TIME_SERIES, recommended="bar", unit="$")


def format_stock_splits(data: Any) -> Dict[str, Any]:
    """
    Format get_stock_splits output as viz-json table with chart hints.
    
    Args:
        data: API response with stock splits data
    
    Returns:
        Dict with 'table' and 'chartHints' (KEY_VALUE - event data)
    """
    # Extract items
    items: List[Dict[str, Any]] = []
    if isinstance(data, list):
        items = data
    elif isinstance(data, dict):
        items = data.get("results", data.get("data", data.get("splits", [])))
        if isinstance(items, dict):
            items = [items]
    
    if not items:
        table = {
            "type": "table",
            "title": "Stock Splits",
            "data": {
                "headers": ["Message"],
                "rows": [["No stock splits data available"]]
            }
        }
        return with_chart_hints(table, DataCategory.KEY_VALUE)
    
    # Map adjustment types to readable labels
    adjustment_map = {
        "forward_split": "Forward Split",
        "reverse_split": "Reverse Split"
    }
    
    headers = ["Execution Date", "Ticker", "Split Ratio", "Type"]
    
    rows = []
    for item in items:
        if not isinstance(item, dict):
            continue
        split_from = item.get("splitFrom", 1)
        split_to = item.get("splitTo", 1)
        split_ratio = f"{split_from}:{split_to}"
        
        adjustment_type = item.get("adjustmentType", "")
        type_label = adjustment_map.get(adjustment_type, adjustment_type.replace("_", " ").title())
        
        rows.append([
            _fmt_date(item.get("executionDate")),
            item.get("ticker", ""),
            split_ratio,
            type_label
        ])
    
    table = {
        "type": "table",
        "title": f"Stock Splits ({len(rows)})",
        "data": {
            "headers": headers,
            "rows": rows
        }
    }
    
    # KEY_VALUE/event data - no charts applicable
    return with_chart_hints(table, DataCategory.KEY_VALUE)


def format_earnings_surprises(data: Any) -> Dict[str, Any]:
    """
    Format get_earnings_surprises output as viz-json table with chart hints.
    
    Args:
        data: API response with earnings surprises data
    
    Returns:
        Dict with 'table' and 'chartHints' (COMPARISON)
    """
    # Extract items
    items: List[Dict[str, Any]] = []
    if isinstance(data, list):
        items = data
    elif isinstance(data, dict):
        items = data.get("earningSurprises", data.get("data", data.get("surprises", [])))
        if isinstance(items, dict):
            items = [items]
    
    if not items:
        table = {
            "type": "table",
            "title": "Earnings Surprises",
            "data": {
                "headers": ["Message"],
                "rows": [["No earnings surprises data available"]]
            }
        }
        return with_chart_hints(table, DataCategory.KEY_VALUE)
    
    # Get symbol from first item
    symbol = items[0].get("symbol", "Unknown") if items and isinstance(items[0], dict) else "Unknown"
    
    headers = ["Period", "Year", "Quarter", "Actual", "Estimate", "Surprise", "Surprise %"]
    
    rows = []
    for item in items:
        if not isinstance(item, dict):
            continue
        surprise_pct = item.get("surprisePercent")
        # Format surprise percent with + or - sign
        if surprise_pct is not None:
            surprise_pct_str = f"+{surprise_pct:.2f}%" if surprise_pct >= 0 else f"{surprise_pct:.2f}%"
        else:
            surprise_pct_str = ""
        
        surprise = item.get("surprise")
        if surprise is not None:
            surprise_str = f"+${surprise:.2f}" if surprise >= 0 else f"-${abs(surprise):.2f}"
        else:
            surprise_str = ""
        
        rows.append([
            item.get("period", ""),
            _fmt_year(item.get("year")),
            f"Q{item.get('quarter', '')}" if item.get("quarter") else "",
            f"${item.get('actual', 0):.2f}" if item.get("actual") is not None else "",
            f"${item.get('estimate', 0):.2f}" if item.get("estimate") is not None else "",
            surprise_str,
            surprise_pct_str
        ])
    
    table = {
        "type": "table",
        "title": f"Earnings Surprises - {symbol} ({len(rows)})",
        "data": {
            "headers": headers,
            "rows": rows
        }
    }
    
    # COMPARISON data - actual vs estimate comparison over time
    return with_chart_hints(table, DataCategory.COMPARISON, recommended="bar", unit="$", series_field="period")


def format_eps_estimate(data: Any) -> Dict[str, Any]:
    """
    Format get_eps_estimate output as viz-json table with chart hints.

    Args:
        data: API response with EPS estimates

    Returns:
        Dict with 'table' and 'chartHints' (TIME_SERIES)
    """
    # Extract data
    items: List[Dict[str, Any]] = []
    symbol = "Unknown"
    freq = ""

    if isinstance(data, dict):
        inner_data = data.get("epsEstimates", data.get("data", data))
        items = inner_data.get("data", [])
        symbol = inner_data.get("symbol", "Unknown")
        freq = inner_data.get("freq", "")
    elif isinstance(data, list):
        items = data
    
    if not items:
        table = {
            "type": "table",
            "title": f"EPS Estimate - {symbol}",
            "data": {
                "headers": ["Message"],
                "rows": [["No EPS estimate data available"]]
            }
        }
        return with_chart_hints(table, DataCategory.KEY_VALUE)
    
    headers = ["Period", "Year", "Quarter", "EPS Avg", "EPS High", "EPS Low", "# Analysts"]
    
    rows = []
    for item in items:
        if not isinstance(item, dict):
            continue
        rows.append([
            item.get("period", ""),
            _fmt_year(item.get("year")),
            f"Q{item.get('quarter', '')}" if item.get("quarter") else "",
            f"${item.get('epsAvg', 0):.2f}" if item.get("epsAvg") is not None else "",
            f"${item.get('epsHigh', 0):.2f}" if item.get("epsHigh") is not None else "",
            f"${item.get('epsLow', 0):.2f}" if item.get("epsLow") is not None else "",
            _fmt_int(item.get("numberAnalysts"))
        ])
    
    freq_label = f" ({freq})" if freq else ""
    table = {
        "type": "table",
        "title": f"EPS Estimate - {symbol}{freq_label} ({len(rows)})",
        "data": {
            "headers": headers,
            "rows": rows
        }
    }
    
    # TIME_SERIES data - EPS estimates over periods
    return with_chart_hints(table, DataCategory.TIME_SERIES, recommended="bar", unit="$")


def format_ebit_estimate(data: Any) -> Dict[str, Any]:
    """
    Format get_ebit_estimate output as viz-json table with chart hints.

    Args:
        data: API response with EBIT estimates

    Returns:
        Dict with 'table' and 'chartHints' (TIME_SERIES)
    """
    # Extract data
    items: List[Dict[str, Any]] = []
    symbol = "Unknown"
    freq = ""

    if isinstance(data, dict):
        inner_data = data.get("ebitEstimates", data.get("data", data))
        items = inner_data.get("data", [])
        symbol = inner_data.get("symbol", "Unknown")
        freq = inner_data.get("freq", "")
    elif isinstance(data, list):
        items = data
    
    if not items:
        table = {
            "type": "table",
            "title": f"EBIT Estimate - {symbol}",
            "data": {
                "headers": ["Message"],
                "rows": [["No EBIT estimate data available"]]
            }
        }
        return with_chart_hints(table, DataCategory.KEY_VALUE)
    
    headers = ["Period", "Year", "Quarter", "EBIT Avg", "EBIT High", "EBIT Low", "# Analysts"]
    
    rows = []
    for item in items:
        if not isinstance(item, dict):
            continue
        rows.append([
            item.get("period", ""),
            _fmt_year(item.get("year")),
            f"Q{item.get('quarter', '')}" if item.get("quarter") else "",
            _format_large_number(item.get("ebitAvg")),
            _format_large_number(item.get("ebitHigh")),
            _format_large_number(item.get("ebitLow")),
            _fmt_int(item.get("numberAnalysts"))
        ])
    
    freq_label = f" ({freq})" if freq else ""
    table = {
        "type": "table",
        "title": f"EBIT Estimate - {symbol}{freq_label} ({len(rows)})",
        "data": {
            "headers": headers,
            "rows": rows
        }
    }
    
    # TIME_SERIES data - EBIT estimates over periods
    return with_chart_hints(table, DataCategory.TIME_SERIES, recommended="bar", unit="$")


def format_ebitda_estimate(data: Any) -> Dict[str, Any]:
    """
    Format get_ebitda_estimate output as viz-json table with chart hints.

    Args:
        data: API response with EBITDA estimates

    Returns:
        Dict with 'table' and 'chartHints' (TIME_SERIES)
    """
    # Extract data
    items: List[Dict[str, Any]] = []
    symbol = "Unknown"
    freq = ""

    if isinstance(data, dict):
        inner_data = data.get("ebitdaEstimates", data.get("data", data))
        items = inner_data.get("data", [])
        symbol = inner_data.get("symbol", "Unknown")
        freq = inner_data.get("freq", "")
    elif isinstance(data, list):
        items = data
    
    if not items:
        table = {
            "type": "table",
            "title": f"EBITDA Estimate - {symbol}",
            "data": {
                "headers": ["Message"],
                "rows": [["No EBITDA estimate data available"]]
            }
        }
        return with_chart_hints(table, DataCategory.KEY_VALUE)
    
    headers = ["Period", "Year", "Quarter", "EBITDA Avg", "EBITDA High", "EBITDA Low", "# Analysts"]
    
    rows = []
    for item in items:
        if not isinstance(item, dict):
            continue
        rows.append([
            item.get("period", ""),
            _fmt_year(item.get("year")),
            f"Q{item.get('quarter', '')}" if item.get("quarter") else "",
            _format_large_number(item.get("ebitdaAvg")),
            _format_large_number(item.get("ebitdaHigh")),
            _format_large_number(item.get("ebitdaLow")),
            _fmt_int(item.get("numberAnalysts"))
        ])
    
    freq_label = f" ({freq})" if freq else ""
    table = {
        "type": "table",
        "title": f"EBITDA Estimate - {symbol}{freq_label} ({len(rows)})",
        "data": {
            "headers": headers,
            "rows": rows
        }
    }
    
    # TIME_SERIES data - EBITDA estimates over periods
    return with_chart_hints(table, DataCategory.TIME_SERIES, recommended="bar", unit="$")


def format_upgrade_downgrade(data: Any) -> Dict[str, Any]:
    """
    Format get_upgrade_downgrade output as viz-json table with chart hints.
    
    Args:
        data: API response with upgrade/downgrade data
    
    Returns:
        Dict with 'table' and 'chartHints' (KEY_VALUE - event data)
    """
    # Extract items
    items: List[Dict[str, Any]] = []
    if isinstance(data, list):
        items = data
    elif isinstance(data, dict):
        items = data.get("upgradeDowngrades", data.get("data", data.get("upgrades", data.get("downgrades", []))))
        if isinstance(items, dict):
            items = [items]
    
    if not items:
        table = {
            "type": "table",
            "title": "Upgrade/Downgrade",
            "data": {
                "headers": ["Message"],
                "rows": [["No upgrade/downgrade data available"]]
            }
        }
        return with_chart_hints(table, DataCategory.KEY_VALUE)
    
    # Map action codes to readable labels
    action_map = {
        "up": "Upgrade",
        "down": "Downgrade",
        "reit": "Reiterate",
        "init": "Initiated",
        "main": "Maintains"
    }
    
    headers = ["Date", "Symbol", "Company", "Action", "From Grade", "To Grade"]
    
    rows = []
    for item in items:
        if not isinstance(item, dict):
            continue
        date_str = _fmt_date(item.get("gradeTime"))
        
        # Map action to readable label
        action = item.get("action", "")
        action_label = action_map.get(action, action.capitalize() if action else "")
        
        rows.append([
            date_str,
            item.get("symbol", ""),
            item.get("company", ""),
            action_label,
            item.get("fromGrade", ""),
            item.get("toGrade", "")
        ])
    
    table = {
        "type": "table",
        "title": f"Upgrade/Downgrade ({len(rows)})",
        "data": {
            "headers": headers,
            "rows": rows
        }
    }
    
    # KEY_VALUE/event data - no charts applicable
    return with_chart_hints(table, DataCategory.KEY_VALUE)


def format_analyst_insights(data: Any) -> Dict[str, Any]:
    """
    Format get_analyst_insights output as viz-json table with chart hints.
    
    Args:
        data: API response with analyst insights
    
    Returns:
        Dict with 'table' and 'chartHints' (KEY_VALUE - text data)
    """
    # Extract insights
    insights: List[Dict[str, Any]] = []
    if isinstance(data, list):
        insights = data
    elif isinstance(data, dict):
        insights = data.get("insights", data.get("data", []))
        if isinstance(insights, dict):
            insights = [insights]
    
    if not insights:
        table = {
            "type": "table",
            "title": "Analyst Insights",
            "data": {
                "headers": ["Message"],
                "rows": [["No analyst insights available"]]
            }
        }
        return with_chart_hints(table, DataCategory.KEY_VALUE)
    
    headers = [
        "Date", "Symbol", "Name", "Action", "Rating", 
        "Price Target", "Firm", "Insights Summary"
    ]
    
    rows = []
    for i in insights:
        if not isinstance(i, dict):
            continue
        security = i.get("security", {}) or {}
        # Truncate insights to first 200 chars for table display
        insights_text = i.get("analystInsights", "")
        if len(insights_text) > 200:
            insights_text = insights_text[:200] + "..."
        
        rows.append([
            _fmt_date(i.get("date")),
            security.get("symbol", ""),
            security.get("name", ""),
            i.get("action", ""),
            i.get("rating", ""),
            _fmt_dollar(i.get("pt")),
            i.get("firm", ""),
            insights_text
        ])
    
    table = {
        "type": "table",
        "title": f"Analyst Insights ({len(rows)})",
        "data": {
            "headers": headers,
            "rows": rows
        }
    }
    
    # KEY_VALUE/text data - no charts applicable
    return with_chart_hints(table, DataCategory.KEY_VALUE)