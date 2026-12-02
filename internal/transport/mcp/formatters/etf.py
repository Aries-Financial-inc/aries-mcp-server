"""Viz-json formatters for ETF tools."""

from typing import Any, Dict, List

from ._format_helpers import _fmt_date, _fmt_dollar
from .chart_hints import DataCategory, with_chart_hints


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


def format_etf_country_exposure(data: Any) -> Dict[str, Any]:
    """
    Format get_etf_country_exposure output as viz-json table with chart hints.
    
    Args:
        data: API response with country exposure data
    
    Returns:
        Dict with 'table' and 'chartHints' (DISTRIBUTION)
    """
    # Extract data
    countries: List[Dict[str, Any]] = []
    symbol = "Unknown"
    
    if isinstance(data, dict):
        inner_data = data.get("data", data)
        countries = inner_data.get("countryExposure", [])
        symbol = inner_data.get("symbol", "Unknown")
    elif isinstance(data, list):
        countries = data
    
    if not countries:
        table = {
            "type": "table",
            "title": f"ETF Country Exposure - {symbol}",
            "data": {
                "headers": ["Message"],
                "rows": [["No country exposure data available"]]
            }
        }
        return with_chart_hints(table, DataCategory.KEY_VALUE)
    
    # Curated columns
    headers = ["Country", "Exposure %"]
    
    rows = []
    for item in countries:
        if not isinstance(item, dict):
            continue
        exposure = item.get("exposure")
        exposure_str = f"{exposure:.2f}%" if exposure is not None else ""
        
        rows.append([
            item.get("country", ""),
            exposure_str
        ])
    
    table = {
        "type": "table",
        "title": f"ETF Country Exposure - {symbol} ({len(rows)})",
        "data": {
            "headers": headers,
            "rows": rows
        }
    }
    
    return with_chart_hints(table, DataCategory.DISTRIBUTION, recommended="pie", unit="%")


def format_etf_sector_exposure(data: Any) -> Dict[str, Any]:
    """
    Format get_etf_sector_exposure output as viz-json table with chart hints.
    
    Args:
        data: API response with sector exposure data
    
    Returns:
        Dict with 'table' and 'chartHints' (DISTRIBUTION)
    """
    # Extract data
    sectors: List[Dict[str, Any]] = []
    symbol = "Unknown"
    
    if isinstance(data, dict):
        inner_data = data.get("data", data)
        sectors = inner_data.get("sectorExposure", [])
        symbol = inner_data.get("symbol", "Unknown")
    elif isinstance(data, list):
        sectors = data
    
    if not sectors:
        table = {
            "type": "table",
            "title": f"ETF Sector Exposure - {symbol}",
            "data": {
                "headers": ["Message"],
                "rows": [["No sector exposure data available"]]
            }
        }
        return with_chart_hints(table, DataCategory.KEY_VALUE)
    
    # Curated columns
    headers = ["Sector", "Exposure %"]
    
    rows = []
    for item in sectors:
        if not isinstance(item, dict):
            continue
        exposure = item.get("exposure")
        exposure_str = f"{exposure:.2f}%" if exposure is not None else ""
        
        rows.append([
            item.get("industry", ""),
            exposure_str
        ])
    
    table = {
        "type": "table",
        "title": f"ETF Sector Exposure - {symbol} ({len(rows)})",
        "data": {
            "headers": headers,
            "rows": rows
        }
    }
    
    return with_chart_hints(table, DataCategory.DISTRIBUTION, recommended="pie", unit="%")


def format_etf_holdings(data: Any) -> Dict[str, Any]:
    """
    Format get_etf_holdings output as viz-json table with chart hints.
    
    Args:
        data: API response with ETF holdings data
    
    Returns:
        Dict with 'table' and 'chartHints' (DISTRIBUTION)
    """
    # Extract data
    holdings: List[Dict[str, Any]] = []
    symbol = "Unknown"
    at_date = ""
    num_holdings = 0
    
    if isinstance(data, dict):
        inner_data = data.get("data", data)
        holdings = inner_data.get("holdings", [])
        symbol = inner_data.get("symbol", "Unknown")
        at_date = inner_data.get("atDate", "")
        num_holdings = inner_data.get("numberOfHoldings", len(holdings))
    elif isinstance(data, list):
        holdings = data
        num_holdings = len(holdings)
    
    if not holdings:
        table = {
            "type": "table",
            "title": f"ETF Holdings - {symbol}",
            "data": {
                "headers": ["Message"],
                "rows": [["No ETF holdings data available"]]
            }
        }
        return with_chart_hints(table, DataCategory.KEY_VALUE)
    
    # Curated columns
    headers = ["Symbol", "Name", "Asset Type", "Weight %", "Shares", "Value"]
    
    rows = []
    for item in holdings:
        if not isinstance(item, dict):
            continue
        percent = item.get("percent")
        percent_str = f"{percent:.2f}%" if percent is not None else ""
        
        shares = item.get("share")
        shares_str = f"{shares:,}" if shares is not None else ""
        
        rows.append([
            item.get("symbol", ""),
            item.get("name", ""),
            item.get("assetType", ""),
            percent_str,
            shares_str,
            _format_large_number(item.get("value"))
        ])
    
    date_label = f" as of {at_date}" if at_date else ""
    table = {
        "type": "table",
        "title": f"ETF Holdings - {symbol}{date_label} ({len(rows)} of {num_holdings})",
        "data": {
            "headers": headers,
            "rows": rows
        }
    }
    
    return with_chart_hints(table, DataCategory.DISTRIBUTION, recommended="pie", unit="%")


def format_etf_profile(data: Any) -> Dict[str, Any]:
    """
    Format get_etf_profile output as viz-json table.
    
    Args:
        data: API response with ETF profile data
    
    Returns:
        Dict with 'table' and 'chartHints' (KEY_VALUE)
    """
    # Extract data
    profile: Dict[str, Any] = {}
    symbol = "Unknown"
    
    if isinstance(data, dict):
        inner_data = data.get("data", data)
        profile = inner_data.get("profile", inner_data)
        symbol = inner_data.get("symbol", "Unknown")
    
    if not profile:
        table = {
            "type": "table",
            "title": f"ETF Profile - {symbol}",
            "data": {
                "headers": ["Message"],
                "rows": [["No ETF profile data available"]]
            }
        }
        return with_chart_hints(table, DataCategory.KEY_VALUE)
    
    # Format expense ratio as percentage
    expense_ratio = profile.get("expenseRatio")
    expense_ratio_str = f"{expense_ratio:.2f}%" if expense_ratio is not None else ""
    
    # Build key-value pairs for display
    rows = [
        ["Name", profile.get("name", "")],
        ["Symbol", symbol],
        ["Asset Class", profile.get("assetClass", "")],
        ["Investment Segment", profile.get("investmentSegment", "")],
        ["Tracking Index", profile.get("trackingIndex", "")],
        ["ETF Company", profile.get("etfCompany", "")],
        ["AUM", _format_large_number(profile.get("aum"))],
        ["NAV", _fmt_dollar(profile.get("nav"))],
        ["NAV Currency", profile.get("navCurrency", "")],
        ["Expense Ratio", expense_ratio_str],
        ["Avg Volume", f"{profile.get('avgVolume', 0):,}" if profile.get("avgVolume") else ""],
        ["P/E Ratio", f"{profile.get('priceToEarnings', 0):.2f}" if profile.get("priceToEarnings") else ""],
        ["P/B Ratio", f"{profile.get('priceToBook', 0):.2f}" if profile.get("priceToBook") else ""],
        ["Inception Date", _fmt_date(profile.get("inceptionDate"))],
        ["Domicile", profile.get("domicile", "")],
        ["ISIN", profile.get("isin", "")],
        ["CUSIP", profile.get("cusip", "")],
    ]
    
    # Filter out empty rows
    rows = [[k, v] for k, v in rows if v]
    
    table = {
        "type": "table",
        "title": f"ETF Profile - {symbol}",
        "data": {
            "headers": ["Field", "Value"],
            "rows": rows
        }
    }
    
    # KEY_VALUE data - no charts applicable
    return with_chart_hints(table, DataCategory.KEY_VALUE)
