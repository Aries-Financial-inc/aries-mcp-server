"""Viz-json formatters for ownership tools."""

import math
from typing import Any, Dict, List, Optional

from ._format_helpers import _fmt_date, _fmt_dollar
from .chart_hints import DataCategory, with_chart_hints


def format_institutional_ownership(data: Any) -> Dict[str, Any]:
    """
    Format get_institutional_ownership output as viz-json table with chart hints.
    
    Args:
        data: API response with institutional ownership data
    
    Returns:
        Dict with 'table' and 'chartHints' (DISTRIBUTION)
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
            "title": "Institutional Ownership",
            "data": {
                "headers": ["Message"],
                "rows": [["No institutional ownership data available"]]
            }
        }
        return with_chart_hints(table, DataCategory.KEY_VALUE)
    
    # Curated columns
    headers = ["Institution", "Symbol", "Shares", "Change", "Value", "CUSIP"]
    
    rows = []
    for item in items:
        if not isinstance(item, dict):
            continue
        shares = item.get("share", 0)
        change = item.get("change", 0)
        value = item.get("value", 0)
        
        rows.append([
            item.get("name", ""),
            item.get("symbol", ""),
            f"{shares:,}" if shares else "",
            f"{change:+,}" if change else "",
            f"${value:,}" if value else "",
            item.get("cusip", "")
        ])
    
    table = {
        "type": "table",
        "title": f"Institutional Ownership ({len(rows)})",
        "data": {
            "headers": headers,
            "rows": rows
        }
    }
    
    # DISTRIBUTION data - ownership by institution
    return with_chart_hints(table, DataCategory.DISTRIBUTION, recommended="pie", unit="%")


def format_institutional_portfolio(data: Any) -> Dict[str, Any]:
    """
    Format get_institutional_portfolio output as viz-json table with chart hints.
    
    Args:
        data: API response with portfolio holdings
    
    Returns:
        Dict with 'table' and 'chartHints' (DISTRIBUTION)
    """
    # Extract holdings array
    holdings: List[Dict[str, Any]] = []
    if isinstance(data, list):
        holdings = data
    elif isinstance(data, dict):
        holdings = data.get("holdings", data.get("data", []))
        if isinstance(holdings, dict):
            holdings = [holdings]
    
    if not holdings:
        table = {
            "type": "table",
            "title": "Institutional Portfolio",
            "data": {
                "headers": ["Message"],
                "rows": [["No portfolio holdings available"]]
            }
        }
        return with_chart_hints(table, DataCategory.KEY_VALUE)
    
    # Curated columns
    headers = ["Symbol", "Name", "Shares", "Change", "Value", "CUSIP"]
    
    rows = []
    for h in holdings:
        if not isinstance(h, dict):
            continue
        shares = h.get("share", 0)
        change = h.get("change", 0)
        value = h.get("value", 0)
        
        rows.append([
            h.get("symbol", ""),
            h.get("name", ""),
            f"{shares:,}" if shares else "",
            f"{change:+,}" if change else "",
            f"${value:,}" if value else "",
            h.get("cusip", "")
        ])
    
    table = {
        "type": "table",
        "title": f"Institutional Portfolio ({len(rows)})",
        "data": {
            "headers": headers,
            "rows": rows
        }
    }
    
    # DISTRIBUTION data - portfolio holdings breakdown
    return with_chart_hints(table, DataCategory.DISTRIBUTION, recommended="pie", unit="%")


def format_insider_transactions(
    data: Any,
    page: int = 1,
    page_size: int = 50,
    total: Optional[int] = None,
) -> Dict[str, Any]:
    """Format get_insider_transactions output as viz-json table with chart hints.

    When *total* is provided the response includes a ``pagination`` object
    so clients can navigate through large result sets.
    """
    # Extract transactions array
    transactions: List[Dict[str, Any]] = []
    if isinstance(data, list):
        transactions = data
    elif isinstance(data, dict):
        transactions = data.get("transactions", data.get("data", []))
        if isinstance(transactions, dict):
            transactions = [transactions]

    if not transactions:
        table = {
            "type": "table",
            "title": "Insider Transactions",
            "data": {
                "headers": ["Message"],
                "rows": [["No insider transactions available"]],
            },
        }
        return with_chart_hints(table, DataCategory.KEY_VALUE)

    # Curated columns
    headers = ["Name", "Transaction Date", "Code", "Shares", "Change", "Price", "Filing Date"]

    rows = []
    for t in transactions:
        if not isinstance(t, dict):
            continue
        shares = t.get("share", 0)
        change = t.get("change", 0)
        price = t.get("transactionPrice", 0)

        rows.append([
            t.get("name", ""),
            _fmt_date(t.get("transactionDate")),
            t.get("transactionCode", ""),
            f"{shares:,}" if shares else "",
            f"{change:+,}" if change else "",
            _fmt_dollar(price) if price else "-",
            _fmt_date(t.get("filingDate")),
        ])

    # Build title with pagination context
    if total is not None:
        total_pages = math.ceil(total / page_size) if page_size else 1
        title = (
            f"Insider Transactions "
            f"(Page {page}/{total_pages}, {total} total results)"
        )
    else:
        title = f"Insider Transactions ({len(rows)})"

    table = {
        "type": "table",
        "title": title,
        "data": {
            "headers": headers,
            "rows": rows,
        },
    }

    result = with_chart_hints(table, DataCategory.TIME_SERIES, recommended="bar")

    # Attach pagination metadata when total is known
    if total is not None:
        total_pages = math.ceil(total / page_size) if page_size else 1
        result["pagination"] = {
            "page": page,
            "pageSize": page_size,
            "totalResults": total,
            "totalPages": total_pages,
            "hasNextPage": page < total_pages,
        }

    return result


def format_fund_ownership(data: Any) -> Dict[str, Any]:
    """
    Format get_fund_ownership output as viz-json table with chart hints.
    
    Args:
        data: API response with fund ownership data
    
    Returns:
        Dict with 'table' and 'chartHints' (DISTRIBUTION)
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
            "title": "Fund Ownership",
            "data": {
                "headers": ["Message"],
                "rows": [["No fund ownership data available"]]
            }
        }
        return with_chart_hints(table, DataCategory.KEY_VALUE)
    
    # Curated columns
    headers = ["Fund Name", "Shares", "Change", "Filing Date", "% of Shares"]
    
    rows = []
    for item in items:
        if not isinstance(item, dict):
            continue
        shares = item.get("share", 0)
        change = item.get("change", 0)
        pct = item.get("percentOfShares", 0)
        
        rows.append([
            item.get("name", ""),
            f"{shares:,}" if shares else "",
            f"{change:+,}" if change else "",
            _fmt_date(item.get("filingDate")),
            f"{pct:.2f}%" if pct else "-"
        ])
    
    table = {
        "type": "table",
        "title": f"Fund Ownership ({len(rows)})",
        "data": {
            "headers": headers,
            "rows": rows
        }
    }
    
    # DISTRIBUTION data - fund ownership breakdown
    return with_chart_hints(table, DataCategory.DISTRIBUTION, recommended="pie", unit="%")


def format_ownership_data(data: Any) -> Dict[str, Any]:
    """
    Format get_ownership_data output as viz-json table with chart hints.
    
    Args:
        data: API response with ownership data
    
    Returns:
        Dict with 'table' and 'chartHints' (DISTRIBUTION)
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
            "title": "Ownership Data",
            "data": {
                "headers": ["Message"],
                "rows": [["No ownership data available"]]
            }
        }
        return with_chart_hints(table, DataCategory.KEY_VALUE)
    
    # Curated columns
    headers = ["Name", "Shares", "Change", "Filing Date", "% of Shares"]
    
    rows = []
    for item in items:
        if not isinstance(item, dict):
            continue
        shares = item.get("share", 0)
        change = item.get("change", 0)
        pct = item.get("percentOfShares", 0)
        
        rows.append([
            item.get("name", ""),
            f"{shares:,}" if shares else "",
            f"{change:+,}" if change else "",
            _fmt_date(item.get("filingDate")),
            f"{pct:.2f}%" if pct else "-"
        ])
    
    table = {
        "type": "table",
        "title": f"Ownership Data ({len(rows)})",
        "data": {
            "headers": headers,
            "rows": rows
        }
    }
    
    # DISTRIBUTION data - ownership breakdown
    return with_chart_hints(table, DataCategory.DISTRIBUTION, recommended="pie", unit="%")
