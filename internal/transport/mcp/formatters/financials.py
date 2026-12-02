"""Viz-json formatters for financials tools."""

import math
import re
from typing import Any, Dict, List, Optional

from ._format_helpers import _fmt_date, _fmt_dollar
from .chart_hints import DataCategory, with_chart_hints


def _format_value(value: Any, unit: str) -> str:
    """Format financial value with appropriate unit."""
    if value is None:
        return "-"
    
    if unit == "usd":
        if abs(value) >= 1_000_000_000:
            return f"${value/1_000_000_000:.2f}B"
        elif abs(value) >= 1_000_000:
            return f"${value/1_000_000:.2f}M"
        else:
            return f"${value:,.0f}"
    elif unit == "shares":
        if abs(value) >= 1_000_000_000:
            return f"{value/1_000_000_000:.2f}B"
        elif abs(value) >= 1_000_000:
            return f"{value/1_000_000:.2f}M"
        else:
            return f"{value:,.0f}"
    elif unit == "usd/share":
        return f"${value:.2f}"
    else:
        return str(value)


def _format_millions(value: Any) -> str:
    """Format value in millions."""
    if value is None:
        return "-"
    if abs(value) >= 1000:
        return f"${value/1000:.2f}B"
    return f"${value:.0f}M"


def _income_statement_table(financials: List[Dict[str, Any]]):
    """Curated income-statement columns (Revenue, EBIT, EPS, …)."""
    headers = [
        "Period", "Revenue", "Gross Income", "EBIT", "Net Income",
        "EPS (Diluted)", "R&D", "SG&A", "COGS"
    ]
    rows = []
    for f in financials:
        if not isinstance(f, dict):
            continue
        rows.append([
            f.get("period", ""),
            _format_millions(f.get("revenue")),
            _format_millions(f.get("grossIncome")),
            _format_millions(f.get("ebit")),
            _format_millions(f.get("netIncome")),
            f"${f.get('dilutedEPS', 0):.2f}" if f.get("dilutedEPS") else "-",
            _format_millions(f.get("researchDevelopment")),
            _format_millions(f.get("sgaExpense")),
            _format_millions(f.get("costOfGoodsSold"))
        ])
    return headers, rows


def _generic_statement_table(financials: List[Dict[str, Any]]):
    """Derive columns from the data itself.

    Balance-sheet / cash-flow responses use different field names than the
    income statement, so build the columns from whatever fields are present
    (``period`` first) instead of hard-coding income-statement metrics.
    """
    keys: List[str] = []
    seen: set = set()
    for f in financials:
        if not isinstance(f, dict):
            continue
        for k in f.keys():
            if k not in seen:
                seen.add(k)
                keys.append(k)
    keys = (["period"] if "period" in seen else []) + [k for k in keys if k != "period"]

    headers = [_prettify_field(k) for k in keys]
    rows = []
    for f in financials:
        if not isinstance(f, dict):
            continue
        row = []
        for k in keys:
            v = f.get(k)
            if k == "period":
                row.append(v or "")
            elif isinstance(v, bool):
                row.append(str(v))
            elif isinstance(v, (int, float)):
                row.append(_format_millions(v))
            elif v is None:
                row.append("-")
            else:
                row.append(str(v))
        rows.append(row)
    return headers, rows


def _prettify_field(key: str) -> str:
    """camelCase field name -> spaced Title Case header ('period' -> 'Period')."""
    if not key:
        return ""
    spaced = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", key)
    return spaced[:1].upper() + spaced[1:]


def format_short_volume(data: Any) -> Dict[str, Any]:
    """
    Format get_short_volume output as viz-json table with chart hints.
    
    Args:
        data: API response with short volume results
    
    Returns:
        Dict with 'table' and 'chartHints' (TIME_SERIES)
    """
    # Extract results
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
            "title": "Short Volume",
            "data": {
                "headers": ["Message"],
                "rows": [["No short volume data available"]]
            }
        }
        return with_chart_hints(table, DataCategory.KEY_VALUE)
    
    headers = ["Ticker", "Date", "Short Volume", "Total Volume", "Short Ratio %"]
    
    rows = []
    for r in results:
        if not isinstance(r, dict):
            continue
        rows.append([
            r.get("ticker", ""),
            _fmt_date(r.get("date")),
            f"{r.get('shortVolume', 0):,}",
            f"{r.get('totalVolume', 0):,}",
            f"{r.get('shortVolumeRatio', 0):.2f}%"
        ])
    
    table = {
        "type": "table",
        "title": f"Short Volume ({len(rows)})",
        "data": {
            "headers": headers,
            "rows": rows
        }
    }
    
    # TIME_SERIES data - short volume over time
    return with_chart_hints(table, DataCategory.TIME_SERIES, recommended="bar")


def format_short_interest(data: Any) -> Dict[str, Any]:
    """
    Format get_short_interest output as viz-json table with chart hints.
    
    Args:
        data: API response with short interest results
    
    Returns:
        Dict with 'table' and 'chartHints' (TIME_SERIES)
    """
    # Extract results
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
            "title": "Short Interest",
            "data": {
                "headers": ["Message"],
                "rows": [["No short interest data available"]]
            }
        }
        return with_chart_hints(table, DataCategory.KEY_VALUE)
    
    headers = ["Ticker", "Settlement Date", "Short Interest", "Avg Daily Volume", "Days to Cover"]
    
    rows = []
    for r in results:
        if not isinstance(r, dict):
            continue
        rows.append([
            r.get("ticker", ""),
            _fmt_date(r.get("settlementDate")),
            f"{r.get('shortInterest', 0):,}",
            f"{r.get('avgDailyVolume', 0):,}",
            f"{r.get('daysToCover', 0):.2f}"
        ])
    
    table = {
        "type": "table",
        "title": f"Short Interest ({len(rows)})",
        "data": {
            "headers": headers,
            "rows": rows
        }
    }
    
    # TIME_SERIES data - short interest over time
    return with_chart_hints(table, DataCategory.TIME_SERIES, recommended="line")


def format_income_statements(
    data: Any,
    page: int = 1,
    page_size: int = 50,
    total: Optional[int] = None,
) -> Dict[str, Any]:
    """Format get_income_statements output as viz-json table with chart hints.

    *data* is the already-sliced page of statement rows (cache-backed client-side
    pagination); *total* is the full result count so pagination metadata can be
    included. A raw response dict (``{"results": [...]}``) is also accepted.
    """
    if isinstance(data, list):
        results = data
    elif isinstance(data, dict):
        results = data.get("results", [])
    else:
        results = []

    if not results:
        table = {
            "type": "table",
            "title": "Income Statements",
            "data": {"headers": ["Message"], "rows": [["No income statements available"]]},
        }
        return with_chart_hints(table, DataCategory.KEY_VALUE)

    headers = [
        "Ticker", "Period End", "Fiscal Year", "Quarter", "Timeframe",
        "Revenue", "Gross Profit", "Operating Income", "EBITDA",
        "Net Income", "EPS (Diluted)", "Filing Date",
    ]

    rows = []
    for r in results:
        if not isinstance(r, dict):
            continue
        tickers = r.get("tickers") or []
        ticker = ", ".join(tickers) if isinstance(tickers, list) else str(tickers)
        rows.append([
            ticker,
            _fmt_date(r.get("periodEnd")),
            str(r.get("fiscalYear", "")),
            str(r.get("fiscalQuarter", "")),
            r.get("timeframe", ""),
            _format_value(r.get("revenue"), "usd"),
            _format_value(r.get("grossProfit"), "usd"),
            _format_value(r.get("operatingIncome"), "usd"),
            _format_value(r.get("ebitda"), "usd"),
            _format_value(r.get("netIncomeLossAttributableCommonShareholders"), "usd"),
            _format_value(r.get("dilutedEarningsPerShare"), "usd/share"),
            _fmt_date(r.get("filingDate")),
        ])

    total_results = total if total is not None else len(results)
    total_pages = max(1, -(-total_results // page_size))  # ceil division
    has_next = page < total_pages

    table = {
        "type": "table",
        "title": f"Income Statements (Page {page}/{total_pages}, total results: {total_results})",
        "data": {"headers": headers, "rows": rows},
        "pagination": {
            "page": page,
            "pageSize": page_size,
            "totalResults": total_results,
            "totalPages": total_pages,
            "hasNextPage": has_next,
        },
    }

    # TIME_SERIES data - income metrics over reporting periods
    return with_chart_hints(table, DataCategory.TIME_SERIES, recommended="bar", unit="$")


def format_cash_flow_statements(data: Any) -> Dict[str, Any]:
    """
    Format get_cash_flow_statements output as viz-json table with chart hints.

    Args:
        data: API response with cash flow statement results

    Returns:
        Dict with 'table' and 'chartHints' (TIME_SERIES)
    """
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
            "title": "Cash Flow Statements",
            "data": {
                "headers": ["Message"],
                "rows": [["No cash flow statements available"]]
            }
        }
        return with_chart_hints(table, DataCategory.KEY_VALUE)

    headers = [
        "Ticker", "Period End", "Fiscal Year", "Quarter", "Timeframe",
        "Net Income", "Operating CF", "Investing CF", "Financing CF",
        "Change in Cash", "Filing Date",
    ]

    rows = []
    for r in results:
        if not isinstance(r, dict):
            continue
        tickers = r.get("tickers") or []
        ticker = ", ".join(tickers) if isinstance(tickers, list) else str(tickers)
        rows.append([
            ticker,
            _fmt_date(r.get("periodEnd")),
            str(r.get("fiscalYear", "")),
            str(r.get("fiscalQuarter", "")),
            r.get("timeframe", ""),
            _format_value(r.get("netIncome"), "usd"),
            _format_value(r.get("netCashFromOperatingActivities"), "usd"),
            _format_value(r.get("netCashFromInvestingActivities"), "usd"),
            _format_value(r.get("netCashFromFinancingActivities"), "usd"),
            _format_value(r.get("changeInCashAndEquivalents"), "usd"),
            _fmt_date(r.get("filingDate")),
        ])

    table = {
        "type": "table",
        "title": f"Cash Flow Statements ({len(rows)})",
        "data": {
            "headers": headers,
            "rows": rows
        }
    }

    # TIME_SERIES data - cash flows over reporting periods
    return with_chart_hints(table, DataCategory.TIME_SERIES, recommended="bar", unit="$")


def _fmt_ratio_cell(value: Any, spec: str = ".2f", scale: float = 1.0, suffix: str = "") -> str:
    """Ratio or percentage cell. An absent or null upstream value reads as an em dash."""
    if value is None:
        return "—"
    return f"{float(value) * scale:{spec}}{suffix}"


def format_financial_ratios(data: Any) -> Dict[str, Any]:
    """
    Format get_financial_ratios output as viz-json table with chart hints.
    
    Args:
        data: API response with financial ratios
    
    Returns:
        Dict with 'table' and 'chartHints' (KEY_VALUE: mixed units, no chart)
    """
    # Extract results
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
            "title": "Financial Ratios",
            "data": {
                "headers": ["Message"],
                "rows": [["No financial ratios available"]]
            }
        }
        return with_chart_hints(table, DataCategory.KEY_VALUE)
    
    headers = [
        "Ticker", "Price", "P/E", "P/B", "P/S", "P/FCF",
        "EV/EBITDA", "ROA", "ROE", "D/E", "Current", "Div Yield"
    ]
    
    rows = []
    for r in results:
        if not isinstance(r, dict):
            continue
        rows.append([
            r.get("ticker", ""),
            _fmt_dollar(r.get("price")),
            _fmt_ratio_cell(r.get("priceToEarnings")),
            _fmt_ratio_cell(r.get("priceToBook")),
            _fmt_ratio_cell(r.get("priceToSales")),
            _fmt_ratio_cell(r.get("priceToFreeCashFlow")),
            _fmt_ratio_cell(r.get("evToEbitda")),
            _fmt_ratio_cell(r.get("returnOnAssets"), ".1f", scale=100, suffix="%"),
            _fmt_ratio_cell(r.get("returnOnEquity"), ".1f", scale=100, suffix="%"),
            _fmt_ratio_cell(r.get("debtToEquity")),
            _fmt_ratio_cell(r.get("current")),
            _fmt_ratio_cell(r.get("dividendYield"), ".2f", scale=100, suffix="%")
        ])
    
    table = {
        "type": "table",
        "title": f"Financial Ratios ({len(rows)})",
        "data": {
            "headers": headers,
            "rows": rows
        }
    }
    
    # Ratio columns mix units (dollars, ratios, percentages), so no chart is
    # recommended: a radar or a grouped bar across them compares unlike scales.
    return with_chart_hints(table, DataCategory.KEY_VALUE)


def format_revenue_breakdown(data: Any) -> Dict[str, Any]:
    """
    Format get_revenue_breakdown output as viz-json table with chart hints.
    
    Args:
        data: API response with revenue breakdown
    
    Returns:
        Dict with 'table' and 'chartHints' (DISTRIBUTION)
    """
    # Extract data
    symbol = "Unknown"
    filings: List[Dict[str, Any]] = []
    
    if isinstance(data, dict):
        inner_data = data.get("data", data)
        symbol = inner_data.get("symbol", "Unknown")
        filings = inner_data.get("data", [])
    elif isinstance(data, list):
        filings = data
    
    if not filings:
        table = {
            "type": "table",
            "title": f"Revenue Breakdown - {symbol}",
            "data": {
                "headers": ["Message"],
                "rows": [["No revenue breakdown available"]]
            }
        }
        return with_chart_hints(table, DataCategory.KEY_VALUE)
    
    # Collect all rows from all filings/breakdowns
    all_rows = []
    title_parts = []
    
    for filing in filings[:2]:  # Limit to 2 most recent
        if not isinstance(filing, dict):
            continue
        breakdown = filing.get("breakdown", {})
        end_date = breakdown.get("endDate", "")
        revenue_breakdowns = breakdown.get("revenueBreakdown", [])
        
        for rb in revenue_breakdowns:
            axis = rb.get("axis", "")
            axis_name = axis.replace("srt_", "").replace("Axis", "").replace("Statement", "")
            items = rb.get("data", [])
            
            if items:
                if end_date and axis_name:
                    title_parts.append(f"{axis_name} ({end_date})")
                for item in items:
                    value = item.get("value", 0)
                    pct = item.get("percentage", 0)
                    all_rows.append([
                        item.get("label", ""),
                        _format_value(value, "usd"),
                        f"{pct:.1f}%"
                    ])
    
    if not all_rows:
        table = {
            "type": "table",
            "title": f"Revenue Breakdown - {symbol}",
            "data": {
                "headers": ["Message"],
                "rows": [["No revenue breakdown available"]]
            }
        }
        return with_chart_hints(table, DataCategory.KEY_VALUE)
    
    title = f"{symbol} - Revenue Breakdown"
    if title_parts:
        title = f"{symbol} - Revenue by {title_parts[0]}"
    
    table = {
        "type": "table",
        "title": title,
        "data": {
            "headers": ["Segment", "Revenue", "% of Total"],
            "rows": all_rows
        }
    }
    
    # DISTRIBUTION data - revenue breakdown by segment
    return with_chart_hints(table, DataCategory.DISTRIBUTION, recommended="pie", unit="$")


def format_financial_statements(
    data: Any,
    symbol: str = "Unknown",
    statement: Optional[str] = None,
    page: int = 1,
    page_size: int = 50,
    total: Optional[int] = None,
) -> Dict[str, Any]:
    """
    Format get_financial_statements output as viz-json table with chart hints.

    Args:
        data: Already-sliced page of statement rows (MongoDB-backed
            client-side pagination), or a raw API response dict.
        symbol: The trading symbol the statements belong to.
        statement: Statement type — "ic" uses curated income-statement columns;
            "bs"/"cf" derive columns dynamically from the response fields.
        page: 1-indexed page number of the returned slice.
        page_size: Page size used to produce the slice.
        total: Full (unpaged) result count. When provided, a ``pagination``
            object is attached so clients can navigate large result sets.

    Returns:
        Dict with 'table' and 'chartHints' (TIME_SERIES)
    """
    financials: List[Dict[str, Any]] = []

    if isinstance(data, list):
        financials = data
    elif isinstance(data, dict):
        inner_data = data.get("data", data)
        symbol = inner_data.get("symbol", symbol)
        financials = inner_data.get("financials", [])

    if not financials:
        table = {
            "type": "table",
            "title": f"Financial Statements - {symbol}",
            "data": {
                "headers": ["Message"],
                "rows": [["No financial statements available"]]
            }
        }
        return with_chart_hints(table, DataCategory.KEY_VALUE)

    if (statement or "ic").strip().lower() == "ic":
        headers, rows = _income_statement_table(financials)
    else:
        headers, rows = _generic_statement_table(financials)

    # Build title with pagination context when total is known
    if total is not None:
        total_pages = math.ceil(total / page_size) if page_size else 1
        title = (
            f"Financial Statements - {symbol} "
            f"(Page {page}/{total_pages}, {total} total results)"
        )
    else:
        title = f"Financial Statements - {symbol} ({len(rows)})"

    table = {
        "type": "table",
        "title": title,
        "data": {
            "headers": headers,
            "rows": rows
        }
    }

    # TIME_SERIES data - financial metrics over periods
    result = with_chart_hints(table, DataCategory.TIME_SERIES, recommended="bar", unit="$")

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


def format_reported_financials(data: Any) -> Dict[str, Any]:
    """
    Format get_reported_financials output as viz-json table.
    
    Args:
        data: API response with reported financials
    
    Returns:
        Dict with 'table' and 'chartHints' (KEY_VALUE)
    """
    # Extract data
    symbol = "Unknown"
    filings: List[Dict[str, Any]] = []
    
    if isinstance(data, dict):
        inner_data = data.get("data", data)
        symbol = inner_data.get("symbol", "Unknown")
        filings = inner_data.get("data", [])
    elif isinstance(data, list):
        filings = data
    
    if not filings:
        table = {
            "type": "table",
            "title": f"Reported Financials - {symbol}",
            "data": {
                "headers": ["Message"],
                "rows": [["No reported financials available"]]
            }
        }
        return with_chart_hints(table, DataCategory.KEY_VALUE)
    
    # Combine all financial data into a single table
    all_rows = []
    title_info = ""
    
    for filing in filings[:1]:  # Use most recent filing
        if not isinstance(filing, dict):
            continue
        form = filing.get("form", "")
        year = filing.get("year", "")
        end_date = filing.get("endDate", "")[:10] if filing.get("endDate") else ""
        report = filing.get("report", {})
        title_info = f"({form} {year}, {end_date})"
        
        # Balance Sheet (bs)
        bs = report.get("bs", [])
        if bs:
            all_rows.append(["--- Balance Sheet ---", ""])
            for item in bs[:15]:  # Limit items
                if isinstance(item, dict):
                    all_rows.append([item.get("label", ""), _format_value(item.get("value"), item.get("unit", ""))])
        
        # Income Statement (ic)
        ic = report.get("ic", [])
        if ic:
            all_rows.append(["--- Income Statement ---", ""])
            for item in ic[:15]:  # Limit items
                if isinstance(item, dict):
                    all_rows.append([item.get("label", ""), _format_value(item.get("value"), item.get("unit", ""))])
        
        # Cash Flow (cf)
        cf = report.get("cf", [])
        if cf:
            all_rows.append(["--- Cash Flow ---", ""])
            for item in cf[:15]:  # Limit items
                if isinstance(item, dict):
                    all_rows.append([item.get("label", ""), _format_value(item.get("value"), item.get("unit", ""))])
    
    if not all_rows:
        table = {
            "type": "table",
            "title": f"Reported Financials - {symbol}",
            "data": {
                "headers": ["Message"],
                "rows": [["No financial data available"]]
            }
        }
        return with_chart_hints(table, DataCategory.KEY_VALUE)
    
    table = {
        "type": "table",
        "title": f"Reported Financials - {symbol} {title_info}",
        "data": {
            "headers": ["Item", "Value"],
            "rows": all_rows
        }
    }
    
    # KEY_VALUE data - detailed financial line items
    return with_chart_hints(table, DataCategory.KEY_VALUE)
