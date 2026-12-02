"""Viz-json formatters for company tools."""

from typing import Any, Dict, List

from .chart_hints import DataCategory, with_chart_hints
from .constants import COMPANY_PROFILE_FIELDS


def format_company_metrics(data: Any) -> Dict[str, Any]:
    """
    Format get_company_metrics output as viz-json table with chart hints.
    
    Args:
        data: API response with metrics data
    
    Returns:
        Dict with 'table' and 'chartHints' (TIME_SERIES)
    """
    # Extract data
    symbol = "Unknown"
    series: Dict[str, Any] = {}
    metric: Dict[str, Any] = {}
    
    if isinstance(data, dict):
        symbol = data.get("symbol", "Unknown")
        series = data.get("series", {})
        metric = data.get("metric", {})
    
    all_rows = []
    
    # Process annual series (first key only for simplicity)
    annual = series.get("annual", {})
    if annual:
        for key, values in list(annual.items())[:3]:  # Limit to 3 metrics
            if values and isinstance(values, list):
                all_rows.append([f"--- Annual {key} ---", ""])
                for v in values[:5]:  # Limit to 5 periods
                    all_rows.append([v.get("period", ""), str(v.get("v", ""))])
    
    # Process quarterly series (first key only for simplicity)
    quarterly = series.get("quarterly", {})
    if quarterly:
        for key, values in list(quarterly.items())[:3]:  # Limit to 3 metrics
            if values and isinstance(values, list):
                all_rows.append([f"--- Quarterly {key} ---", ""])
                for v in values[:5]:  # Limit to 5 periods
                    all_rows.append([v.get("period", ""), str(v.get("v", ""))])
    
    # Process metric (key-value pairs)
    if metric:
        all_rows.append(["--- Key Metrics ---", ""])
        for k, v in list(metric.items())[:20]:  # Limit to 20 metrics
            all_rows.append([k, str(v)])
    
    if not all_rows:
        table = {
            "type": "table",
            "title": f"Company Metrics - {symbol}",
            "data": {
                "headers": ["Message"],
                "rows": [["No metrics data available"]]
            }
        }
        return with_chart_hints(table, DataCategory.KEY_VALUE)
    
    table = {
        "type": "table",
        "title": f"Company Metrics - {symbol}",
        "data": {
            "headers": ["Metric", "Value"],
            "rows": all_rows
        }
    }
    
    # TIME_SERIES data - metrics over time
    return with_chart_hints(table, DataCategory.TIME_SERIES, recommended="line")


def format_peer_companies(data: Any) -> Dict[str, Any]:
    """
    Format get_peer_companies output as viz-json table.
    
    Args:
        data: API response with peers array
    
    Returns:
        Dict with 'table' and 'chartHints' (KEY_VALUE)
    """
    # Extract peers array
    peers: List[str] = []
    if isinstance(data, list):
        peers = data
    elif isinstance(data, dict):
        peers = data.get("peers", data.get("data", []))
    
    if not peers:
        table = {
            "type": "table",
            "title": "Peer Companies",
            "data": {
                "headers": ["Message"],
                "rows": [["No peer companies data available"]]
            }
        }
        return with_chart_hints(table, DataCategory.KEY_VALUE)
    
    table = {
        "type": "table",
        "title": f"Peer Companies ({len(peers)})",
        "data": {
            "headers": ["Symbol"],
            "rows": [[p] for p in peers]
        }
    }
    
    # KEY_VALUE data - simple list
    return with_chart_hints(table, DataCategory.KEY_VALUE)


def format_company_executives(data: Any) -> Dict[str, Any]:
    """
    Format get_company_executives output as viz-json table with chart hints.
    
    Args:
        data: API response with executives array
    
    Returns:
        Dict with 'table' and 'chartHints' (COMPARISON)
    """
    # Extract executives array
    executives: List[Dict[str, Any]] = []
    if isinstance(data, list):
        executives = data
    elif isinstance(data, dict):
        executives = data.get("executives", data.get("data", []))
        if isinstance(executives, dict):
            executives = [executives]
    
    if not executives:
        table = {
            "type": "table",
            "title": "Company Executives",
            "data": {
                "headers": ["Message"],
                "rows": [["No executives data available"]]
            }
        }
        return with_chart_hints(table, DataCategory.KEY_VALUE)
    
    # Curated columns
    headers = ["Name", "Position", "Age", "Compensation", "Since"]
    
    rows = []
    for e in executives:
        if not isinstance(e, dict):
            continue
        comp = e.get("compensation", 0)
        currency = e.get("currency", "")
        comp_str = f"${comp:,.0f}" if comp and currency else "-"
        # Upstream sometimes echoes the name into `position`; that is not a title.
        position = e.get("position", "")
        if position == e.get("name"):
            position = "-"
        
        rows.append([
            e.get("name", ""),
            position,
            str(e.get("age", "")),
            comp_str,
            e.get("since", "") or "-"
        ])
    
    table = {
        "type": "table",
        "title": f"Company Executives ({len(rows)})",
        "data": {
            "headers": headers,
            "rows": rows
        }
    }
    
    # COMPARISON data - executive compensation comparison
    return with_chart_hints(table, DataCategory.COMPARISON, recommended="bar")


def _format_profile_value(key: str, value: Any) -> str:
    """Format a single company profile value for display."""
    if value is None or value == "":
        return "-"
    if key == "marketCapitalization":
        v = value if isinstance(value, (int, float)) else 0
        # API returns market cap in millions
        if v >= 1_000_000:
            return f"${v / 1_000_000:.2f}T"
        if v >= 1_000:
            return f"${v / 1_000:.2f}B"
        return f"${v:.2f}M"
    if key == "shareOutstanding":
        v = value if isinstance(value, (int, float)) else 0
        return f"{v:,.2f}"
    if key == "employeeTotal":
        return f"{int(value):,}" if value is not None else "-"
    return str(value).strip()


def format_company_profile(data: Any) -> Dict[str, Any]:
    """
    Format get_company_profile output as viz-json table.
    
    Expects API response as a flat dict with keys: ticker, name, description,
    address, city, state, country, currency, exchange, sector, gsector, ggroup,
    gind, gsubind, naics*, marketCapitalization, shareOutstanding, employeeTotal,
    ipo, weburl, irUrl, phone, logo, isin, cusip, sedol, lei, etc.
    
    Args:
        data: API response with company profile data
    
    Returns:
        Dict with 'table' and 'chartHints' (KEY_VALUE)
    """
    if not data or not isinstance(data, dict):
        table = {
            "type": "table",
            "title": "Company Profile",
            "data": {
                "headers": ["Message"],
                "rows": [["No company profile data available"]]
            }
        }
        return with_chart_hints(table, DataCategory.KEY_VALUE)

    ticker = data.get("ticker", "Unknown")
    name = data.get("name", "Unknown")

    rows = []
    for key, label in COMPANY_PROFILE_FIELDS:
        value = data.get(key)
        display = _format_profile_value(key, value)
        rows.append([label, display])

    table = {
        "type": "table",
        "title": f"Company Profile - {name} ({ticker})",
        "data": {
            "headers": ["Field", "Value"],
            "rows": rows
        }
    }

    return with_chart_hints(table, DataCategory.KEY_VALUE)
