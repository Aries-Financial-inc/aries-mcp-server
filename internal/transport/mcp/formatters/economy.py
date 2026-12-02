"""Viz-json formatters for economy tools."""

from typing import Any, Dict, List

from ._format_helpers import _fmt_date
from .chart_hints import DataCategory, with_chart_hints


def format_inflation_expectations(data: Any) -> Dict[str, Any]:
    """
    Format get_inflation_expectations output as viz-json table with chart hints.
    
    Args:
        data: API response with inflation expectations results
    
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
            "title": "Inflation Expectations",
            "data": {
                "headers": ["Message"],
                "rows": [["No inflation expectations data available"]]
            }
        }
        return with_chart_hints(table, DataCategory.KEY_VALUE)
    
    # Curated columns
    headers = ["Date", "1-Year", "5-Year", "10-Year", "30-Year"]
    
    rows = []
    for item in results:
        if not isinstance(item, dict):
            continue
        model_1y = item.get("model1Year")
        model_5y = item.get("model5Year")
        model_10y = item.get("model10Year")
        model_30y = item.get("model30Year")
        
        rows.append([
            _fmt_date(item.get("date")),
            f"{model_1y:.2f}%" if model_1y is not None else "",
            f"{model_5y:.2f}%" if model_5y is not None else "",
            f"{model_10y:.2f}%" if model_10y is not None else "",
            f"{model_30y:.2f}%" if model_30y is not None else ""
        ])
    
    table = {
        "type": "table",
        "title": f"Inflation Expectations ({len(rows)})",
        "data": {
            "headers": headers,
            "rows": rows
        }
    }
    
    # TIME_SERIES data - inflation expectations over time
    return with_chart_hints(table, DataCategory.TIME_SERIES, recommended="line", unit="%")


def format_inflation(data: Any) -> Dict[str, Any]:
    """
    Format get_inflation output as viz-json table with chart hints.
    
    Args:
        data: API response with inflation (CPI) results
    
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
            "title": "Inflation (CPI)",
            "data": {
                "headers": ["Message"],
                "rows": [["No inflation data available"]]
            }
        }
        return with_chart_hints(table, DataCategory.KEY_VALUE)
    
    # Curated columns
    headers = ["Date", "CPI"]
    
    rows = []
    for item in results:
        if not isinstance(item, dict):
            continue
        cpi = item.get("cpi")
        
        rows.append([
            _fmt_date(item.get("date")),
            f"{cpi:.2f}" if cpi is not None else ""
        ])
    
    table = {
        "type": "table",
        "title": f"Inflation (CPI) ({len(rows)})",
        "data": {
            "headers": headers,
            "rows": rows
        }
    }
    
    # TIME_SERIES data - CPI over time
    return with_chart_hints(table, DataCategory.TIME_SERIES, recommended="line", unit="%")


def format_treasury_yields(data: Any) -> Dict[str, Any]:
    """
    Format get_treasury_yields output as viz-json table with chart hints.
    
    Args:
        data: API response with treasury yields results
    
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
            "title": "Treasury Yields",
            "data": {
                "headers": ["Message"],
                "rows": [["No treasury yields data available"]]
            }
        }
        return with_chart_hints(table, DataCategory.KEY_VALUE)
    
    # Curated columns
    headers = ["Date", "1-Year Yield", "5-Year Yield", "10-Year Yield"]
    
    rows = []
    for item in results:
        if not isinstance(item, dict):
            continue
        yield_1y = item.get("yield1Year")
        yield_5y = item.get("yield5Year")
        yield_10y = item.get("yield10Year")
        
        rows.append([
            _fmt_date(item.get("date")),
            f"{yield_1y:.2f}%" if yield_1y is not None else "",
            f"{yield_5y:.2f}%" if yield_5y is not None else "",
            f"{yield_10y:.2f}%" if yield_10y is not None else ""
        ])
    
    table = {
        "type": "table",
        "title": f"Treasury Yields ({len(rows)})",
        "data": {
            "headers": headers,
            "rows": rows
        }
    }
    
    # TIME_SERIES data - yields over time
    return with_chart_hints(table, DataCategory.TIME_SERIES, recommended="line", unit="%")
