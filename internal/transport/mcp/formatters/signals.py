"""Viz-json formatters for signals tools."""

from typing import Any, Dict, List

from ._format_helpers import _fmt_datetime_et
from .chart_hints import DataCategory, with_chart_hints


def format_bull_bear_signals(data: Any) -> Dict[str, Any]:
    """
    Format get_bull_bear_signals output as viz-json table.
    
    Args:
        data: API response with bullBearCases array
    
    Returns:
        Dict with 'table' and 'chartHints' (KEY_VALUE - text data)
    """
    # Extract cases array
    cases: List[Dict[str, Any]] = []
    if isinstance(data, list):
        cases = data
    elif isinstance(data, dict):
        cases = data.get("bullBearCases", data.get("data", []))
        if isinstance(cases, dict):
            cases = [cases]
    
    if not cases:
        table = {
            "type": "table",
            "title": "Bull/Bear Signals",
            "data": {
                "headers": ["Message"],
                "rows": [["No bull/bear signals data available"]]
            }
        }
        return with_chart_hints(table, DataCategory.KEY_VALUE)
    
    # Curated columns
    headers = ["Ticker", "Company", "Bull Case", "Bear Case", "Last Updated"]
    
    rows = []
    for item in cases:
        if not isinstance(item, dict):
            continue
        
        # Get company name from securities
        securities = item.get("securities", [])
        company_name = securities[0].get("name", "") if securities else ""
        
        updated_str = _fmt_datetime_et(item.get("updated"))
        
        # Truncate bull/bear cases for table display (first 300 chars)
        bull_case = item.get("bullCase", "")
        bear_case = item.get("bearCase", "")
        
        if len(bull_case) > 300:
            bull_case = bull_case[:300] + "..."
        if len(bear_case) > 300:
            bear_case = bear_case[:300] + "..."
        
        rows.append([
            item.get("ticker", ""),
            company_name,
            bull_case,
            bear_case,
            updated_str
        ])
    
    table = {
        "type": "table",
        "title": f"Bull/Bear Signals ({len(rows)})",
        "data": {
            "headers": headers,
            "rows": rows
        }
    }
    
    # KEY_VALUE/text data - no charts applicable
    return with_chart_hints(table, DataCategory.KEY_VALUE)