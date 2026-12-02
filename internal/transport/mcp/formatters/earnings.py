"""Viz-json formatters for earnings/calendar tools."""

from typing import Any, Dict, List

from ._format_helpers import _fmt_date, _fmt_dollar, _fmt_quarter, _fmt_year
from .chart_hints import DataCategory, with_chart_hints


def format_mergers_acquisitions_calendar(data: Any) -> Dict[str, Any]:
    """
    Format get_mergers_acquisitions_calendar output as viz-json table.
    
    Args:
        data: API response with mergersAcquisitions array
    
    Returns:
        Dict with 'table' and 'chartHints' (KEY_VALUE - event data)
    """
    # Extract data array
    ma: List[Dict[str, Any]] = []
    if isinstance(data, list):
        ma = data
    elif isinstance(data, dict):
        ma = data.get("mergersAcquisitions", data.get("data", []))
        if isinstance(ma, dict):
            ma = [ma]
    
    if not ma:
        table = {
            "type": "table",
            "title": "Mergers & Acquisitions Calendar",
            "data": {
                "headers": ["Message"],
                "rows": [["No M&A data available"]]
            }
        }
        return with_chart_hints(table, DataCategory.KEY_VALUE)
    
    # Curated columns in display order
    headers = [
        "Date", "Acquirer", "Acquirer Ticker", "Target", "Target Ticker",
        "Deal Type", "Status", "Currency", "Notes"
    ]
    
    rows = []
    for m in ma:
        if not isinstance(m, dict):
            continue
        rows.append([
            _fmt_date(m.get("date")),
            m.get("acquirerName", ""),
            m.get("acquirerTicker", ""),
            m.get("targetName", ""),
            m.get("targetTicker", ""),
            m.get("dealType", ""),
            m.get("dealStatus", ""),
            m.get("currency", ""),
            m.get("notes", "")
        ])
    
    table = {
        "type": "table",
        "title": f"Mergers & Acquisitions Calendar ({len(rows)})",
        "data": {
            "headers": headers,
            "rows": rows
        }
    }
    
    return with_chart_hints(table, DataCategory.KEY_VALUE)


def format_conference_calls_calendar(data: Any) -> Dict[str, Any]:
    """
    Format get_conference_calls_calendar output as viz-json table.
    
    Args:
        data: API response with conferenceCalls array
    
    Returns:
        Dict with 'table' and 'chartHints' (KEY_VALUE - event data)
    """
    # Extract data array
    calls: List[Dict[str, Any]] = []
    if isinstance(data, list):
        calls = data
    elif isinstance(data, dict):
        calls = data.get("conferenceCalls", data.get("data", []))
        if isinstance(calls, dict):
            calls = [calls]
    
    if not calls:
        table = {
            "type": "table",
            "title": "Conference Calls Calendar",
            "data": {
                "headers": ["Message"],
                "rows": [["No conference calls data available"]]
            }
        }
        return with_chart_hints(table, DataCategory.KEY_VALUE)
    
    # Curated columns in display order
    headers = [
        "Date", "Start Time", "Ticker", "Name", "Exchange",
        "Phone", "Intl Phone", "Access Code", "Webcast URL"
    ]
    
    rows = []
    for c in calls:
        if not isinstance(c, dict):
            continue
        # Format start time (remove seconds if present)
        start_time = c.get("startTime", "")
        if start_time and len(start_time) > 5:
            start_time = start_time[:5]
        
        rows.append([
            _fmt_date(c.get("date")),
            start_time,
            c.get("ticker", ""),
            c.get("name", ""),
            c.get("exchange", ""),
            c.get("phoneNum", ""),
            c.get("internationalNum", ""),
            c.get("accessCode", ""),
            c.get("webcastUrl", "")
        ])
    
    table = {
        "type": "table",
        "title": f"Conference Calls Calendar ({len(rows)})",
        "data": {
            "headers": headers,
            "rows": rows
        }
    }
    
    return with_chart_hints(table, DataCategory.KEY_VALUE)


def _format_value(value: Any) -> str:
    """Format a value for display, handling None and numeric types."""
    if value is None or value == "":
        return ""
    return str(value)


def format_earnings_calendar(data: Any) -> Dict[str, Any]:
    """
    Format get_earnings_calendar output as viz-json table with chart hints.
    
    Args:
        data: API response with earnings array
    
    Returns:
        Dict with 'table' and 'chartHints' (COMPARISON - actual vs estimate)
    """
    # Extract data array
    earnings: List[Dict[str, Any]] = []
    if isinstance(data, list):
        earnings = data
    elif isinstance(data, dict):
        earnings = data.get("earnings", data.get("data", []))
        if isinstance(earnings, dict):
            earnings = [earnings]
    
    if not earnings:
        table = {
            "type": "table",
            "title": "Earnings Calendar",
            "data": {
                "headers": ["Message"],
                "rows": [["No earnings data available"]]
            }
        }
        return with_chart_hints(table, DataCategory.KEY_VALUE)
    
    # Curated columns in display order
    headers = [
        "Date", "Symbol", "Name", "Hour", "Quarter", "Year",
        "EPS Actual", "EPS Est", "EPS Surprise",
        "Revenue Actual", "Revenue Est", "Revenue Surprise",
        "Rating", "Price Target"
    ]
    
    rows = []
    for e in earnings:
        if not isinstance(e, dict):
            continue
        analyst = e.get("analystRating", {}) or {}
        rows.append([
            _fmt_date(e.get("date")),
            e.get("symbol", ""),
            e.get("name", ""),
            e.get("hour", ""),
            _fmt_quarter(e.get("quarter")),
            _fmt_year(e.get("year")),
            _format_value(e.get("epsActual")),
            _format_value(e.get("epsEstimate")),
            _format_value(e.get("epsSurprise")),
            _format_value(e.get("revenueActual")),
            _format_value(e.get("revenueEstimate")),
            _format_value(e.get("revenueSurprise")),
            analyst.get("currentRating", ""),
            _fmt_dollar(analyst.get("priceTarget")),
        ])
    
    table = {
        "type": "table",
        "title": f"Earnings Calendar ({len(rows)})",
        "data": {
            "headers": headers,
            "rows": rows
        }
    }
    
    # COMPARISON data - actual vs estimate comparison
    return with_chart_hints(table, DataCategory.COMPARISON, recommended="bar", unit="$")