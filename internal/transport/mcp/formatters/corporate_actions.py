"""Viz-json formatters for corporate actions tools."""

from typing import Any, Dict, List

from ._format_helpers import _fmt_date, _fmt_dollar
from .chart_hints import DataCategory, with_chart_hints


def format_dividend_history(data: Any) -> Dict[str, Any]:
    """
    Format get_dividend_history output as viz-json table with chart hints.
    
    Args:
        data: API response with dividend results
    
    Returns:
        Dict with 'table' and 'chartHints' (TIME_SERIES)
    """
    # Extract results array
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
            "title": "Dividend History",
            "data": {
                "headers": ["Message"],
                "rows": [["No dividend data available"]]
            }
        }
        return with_chart_hints(table, DataCategory.KEY_VALUE)
    
    # Curated columns
    headers = ["Ticker", "Ex-Dividend Date", "Pay Date", "Amount", "Currency", "Type", "Frequency"]
    
    rows = []
    for d in results:
        if not isinstance(d, dict):
            continue
        amount = d.get("cashAmount", 0)
        currency = d.get("currency", "")
        
        rows.append([
            d.get("ticker", ""),
            _fmt_date(d.get("exDividendDate")),
            _fmt_date(d.get("payDate")),
            _fmt_dollar(amount) if amount else "-",
            currency,
            d.get("distributionType", ""),
            str(d.get("frequency", "")) if d.get("frequency") else "-"
        ])
    
    table = {
        "type": "table",
        "title": f"Dividend History ({len(rows)})",
        "data": {
            "headers": headers,
            "rows": rows
        }
    }
    
    # TIME_SERIES data - dividend payments over time
    return with_chart_hints(table, DataCategory.TIME_SERIES, recommended="bar")


def format_ipo_calendar(data: Any) -> Dict[str, Any]:
    """
    Format get_ipo_calendar output as viz-json table.
    
    Args:
        data: API response with IPO data
    
    Returns:
        Dict with 'table' and 'chartHints' (KEY_VALUE - event data)
    """
    # Extract ipos array
    ipos: List[Dict[str, Any]] = []
    if isinstance(data, list):
        ipos = data
    elif isinstance(data, dict):
        ipos = data.get("ipos", data.get("data", []))
        if isinstance(ipos, dict):
            ipos = [ipos]
    
    if not ipos:
        table = {
            "type": "table",
            "title": "IPO Calendar",
            "data": {
                "headers": ["Message"],
                "rows": [["No IPO data available"]]
            }
        }
        return with_chart_hints(table, DataCategory.KEY_VALUE)
    
    # Curated columns
    headers = ["Date", "Symbol", "Name", "Exchange", "Price Range", "Total Value", "Status"]
    
    rows = []
    for ipo in ipos:
        if not isinstance(ipo, dict):
            continue
        price_from = ipo.get("priceFrom", 0)
        price_to = ipo.get("priceTo", 0)
        if price_from and price_to:
            price_range = f"{_fmt_dollar(price_from)} - {_fmt_dollar(price_to)}"
        elif price_from:
            price_range = _fmt_dollar(price_from)
        else:
            price_range = "-"
        
        total_value = ipo.get("totalSharesValue", 0)
        value_str = f"${total_value:,.0f}" if total_value else "-"
        
        rows.append([
            _fmt_date(ipo.get("date")),
            ipo.get("symbol", "") or "-",
            ipo.get("name", ""),
            ipo.get("exchange", "") or "-",
            price_range,
            value_str,
            ipo.get("status", "")
        ])
    
    table = {
        "type": "table",
        "title": f"IPO Calendar ({len(rows)})",
        "data": {
            "headers": headers,
            "rows": rows
        }
    }
    
    return with_chart_hints(table, DataCategory.KEY_VALUE)
