"""Viz-json formatters for filings tools."""

from typing import Any, Dict, List

from ._format_helpers import _fmt_date
from .chart_hints import DataCategory, with_chart_hints


def format_filing_similarity_index(data: Any) -> Dict[str, Any]:
    """
    Format get_filing_similarity_index output as viz-json table with chart hints.
    
    Args:
        data: API response with similarity data
    
    Returns:
        Dict with 'table' and 'chartHints' (TIME_SERIES)
    """
    # Extract data
    symbol = "Unknown"
    similarity: List[Dict[str, Any]] = []
    
    if isinstance(data, dict):
        inner_data = data.get("data", data)
        symbol = inner_data.get("symbol", "Unknown")
        similarity = inner_data.get("similarity", [])
    elif isinstance(data, list):
        similarity = data
    
    if not similarity:
        table = {
            "type": "table",
            "title": f"Filing Similarity Index - {symbol}",
            "data": {
                "headers": ["Message"],
                "rows": [["No similarity data available"]]
            }
        }
        return with_chart_hints(table, DataCategory.KEY_VALUE)
    
    # Curated columns
    headers = ["Form", "Filed Date", "Item 1", "Item 1A", "Item 2", "Item 7", "Item 7A"]
    
    rows = []
    for s in similarity:
        if not isinstance(s, dict):
            continue
        rows.append([
            s.get("form", ""),
            _fmt_date(s.get("filedDate")),
            f"{s.get('item1', 0)*100:.1f}%" if s.get("item1") else "-",
            f"{s.get('item1a', 0)*100:.1f}%" if s.get("item1a") else "-",
            f"{s.get('item2', 0)*100:.1f}%" if s.get("item2") else "-",
            f"{s.get('item7', 0)*100:.1f}%" if s.get("item7") else "-",
            f"{s.get('item7a', 0)*100:.1f}%" if s.get("item7a") else "-"
        ])
    
    table = {
        "type": "table",
        "title": f"Filing Similarity Index - {symbol} ({len(rows)})",
        "data": {
            "headers": headers,
            "rows": rows
        }
    }
    
    # TIME_SERIES data - similarity over filings
    return with_chart_hints(table, DataCategory.TIME_SERIES, recommended="line")


def format_sec_filings(data: Any) -> Dict[str, Any]:
    """
    Format get_sec_filings output as viz-json table.
    
    Args:
        data: API response with filings array
    
    Returns:
        Dict with 'table' and 'chartHints' (KEY_VALUE)
    """
    # Extract filings array
    filings: List[Dict[str, Any]] = []
    if isinstance(data, list):
        filings = data
    elif isinstance(data, dict):
        filings = data.get("filings", data.get("data", []))
        if isinstance(filings, dict):
            filings = [filings]
    
    if not filings:
        table = {
            "type": "table",
            "title": "SEC Filings",
            "data": {
                "headers": ["Message"],
                "rows": [["No SEC filings available"]]
            }
        }
        return with_chart_hints(table, DataCategory.KEY_VALUE)
    
    # Curated columns
    headers = ["Form", "CIK", "Symbol", "Filed Date", "Accepted Date", "Filing URL"]
    
    rows = []
    for f in filings:
        if not isinstance(f, dict):
            continue
        rows.append([
            f.get("form", ""),
            f.get("cik", ""),
            f.get("symbol", "") or "-",
            _fmt_date(f.get("filedDate")),
            _fmt_date(f.get("acceptedDate"), with_time=True),
            f.get("filingUrl", "")
        ])
    
    table = {
        "type": "table",
        "title": f"SEC Filings ({len(rows)})",
        "data": {
            "headers": headers,
            "rows": rows
        }
    }
    
    return with_chart_hints(table, DataCategory.KEY_VALUE)
