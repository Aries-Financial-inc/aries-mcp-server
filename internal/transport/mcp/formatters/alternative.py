"""Viz-JSON formatters for alternative data tools.

This module provides formatters for ESG, supply chain, social sentiment,
USPTO patents, lobbying, H1B visas, USA spending, congressional trading,
bank branches, COVID-19 data, FDA calendar, investment themes, and
earnings quality scores.
"""

import json
from typing import Any, Dict, List, Optional

from internal.transport.mcp.formatters._format_helpers import (
    _fmt_date,
    _fmt_dollar,
    _fmt_quarter,
    _fmt_year,
)
from internal.transport.mcp.formatters.chart_hints import (
    DataCategory,
    with_chart_hints,
)


def _extract_data_list(data: Any) -> List[Dict[str, Any]]:
    """Extract a list of dicts from the standard {'data': [...]} envelope."""
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        raw = data.get("data", [])
        if isinstance(raw, list):
            return raw
    return []


def _build_table(
    items: List[Any],
    preferred_columns: List[str],
    excluded_fields: set,
    title: str,
    date_columns: Optional[set] = None,
    datetime_columns: Optional[set] = None,
    year_columns: Optional[set] = None,
    quarter_columns: Optional[set] = None,
    dollar_columns: Optional[set] = None,
) -> Dict[str, Any]:
    """Build a viz-json table dict from items using preferred column ordering."""
    if not items or not isinstance(items[0], dict):
        return {
            "type": "table",
            "title": title,
            "data": {
                "headers": ["Value"],
                "rows": [[str(i)] for i in items],
            },
        }

    date_columns = date_columns or set()
    datetime_columns = datetime_columns or set()
    year_columns = year_columns or set()
    quarter_columns = quarter_columns or set()
    dollar_columns = dollar_columns or set()

    available_keys = set(items[0].keys())
    headers = [col for col in preferred_columns if col in available_keys]
    for key in items[0].keys():
        if key not in headers and key not in excluded_fields:
            headers.append(key)

    rows = []
    for item in items:
        if not isinstance(item, dict):
            rows.append([str(item)])
            continue
        row = []
        for header in headers:
            value = item.get(header, "")
            if header in date_columns:
                row.append(_fmt_date(value))
            elif header in datetime_columns:
                row.append(_fmt_date(value, with_time=True))
            elif header in year_columns:
                row.append(_fmt_year(value))
            elif header in quarter_columns:
                row.append(_fmt_quarter(value))
            elif header in dollar_columns:
                row.append(_fmt_dollar(value))
            elif value is None:
                row.append("")
            elif isinstance(value, bool):
                row.append("Yes" if value else "No")
            elif isinstance(value, (list, dict)):
                try:
                    row.append(json.dumps(value))
                except (TypeError, ValueError):
                    row.append(str(value))
            else:
                row.append(str(value))
        rows.append(row)

    return {
        "type": "table",
        "title": title,
        "data": {
            "headers": headers,
            "rows": rows,
        },
    }


def format_social_sentiment(data: Any) -> Dict[str, Any]:
    """
    Format get_social_sentiment response to viz-json table format.

    Args:
        data: API response dict with 'symbol' and 'data' list of hourly sentiment entries

    Returns:
        Dict with 'table' and 'chartHints' keys
    """
    items = _extract_data_list(data)
    symbol = data.get("symbol", "Unknown") if isinstance(data, dict) else "Unknown"

    if not items:
        table = {
            "type": "table",
            "title": f"Social Sentiment - {symbol}",
            "data": {
                "headers": ["Message"],
                "rows": [["No social sentiment data available"]],
            },
        }
        return with_chart_hints(table, DataCategory.KEY_VALUE)

    preferred_columns = [
        "atTime", "score", "mention",
        "positiveScore", "positiveMention",
        "negativeScore", "negativeMention",
    ]
    table = _build_table(
        items, preferred_columns, set(),
        f"Social Sentiment - {symbol} ({len(items)} data points)",
        datetime_columns={"atTime"},
    )
    return with_chart_hints(table, DataCategory.TIME_SERIES, recommended="line")


def format_investment_theme(data: Any) -> Dict[str, Any]:
    """
    Format get_investment_theme response to viz-json table format.

    Args:
        data: API response dict with 'theme' and 'data' list of {symbol} entries

    Returns:
        Dict with 'table' and 'chartHints' keys
    """
    items = _extract_data_list(data)
    theme = data.get("theme", "Unknown") if isinstance(data, dict) else "Unknown"

    if not items:
        table = {
            "type": "table",
            "title": f"Investment Theme - {theme}",
            "data": {
                "headers": ["Message"],
                "rows": [["No investment theme data available"]],
            },
        }
        return with_chart_hints(table, DataCategory.KEY_VALUE)

    preferred_columns = ["symbol"]
    table = _build_table(
        items, preferred_columns, set(),
        f"Investment Theme - {theme} ({len(items)} symbols)",
    )
    return with_chart_hints(table, DataCategory.DISTRIBUTION)


def format_supply_chain(data: Any) -> Dict[str, Any]:
    """
    Format get_supply_chain response to viz-json table format.

    Args:
        data: API response dict with 'symbol' and 'data' list of supply chain entities

    Returns:
        Dict with 'table' and 'chartHints' keys
    """
    items = _extract_data_list(data)
    symbol = data.get("symbol", "Unknown") if isinstance(data, dict) else "Unknown"

    if not items:
        table = {
            "type": "table",
            "title": f"Supply Chain - {symbol}",
            "data": {
                "headers": ["Message"],
                "rows": [["No supply chain data available"]],
            },
        }
        return with_chart_hints(table, DataCategory.KEY_VALUE)

    preferred_columns = [
        "symbol", "name", "customer", "supplier", "country", "industry",
        "twoWeekCorrelation", "oneMonthCorrelation",
        "threeMonthCorrelation", "sixMonthCorrelation",
        "oneYearCorrelation", "twoYearCorrelation",
    ]
    table = _build_table(
        items, preferred_columns, set(),
        f"Supply Chain - {symbol} ({len(items)} entities)",
    )
    return with_chart_hints(table, DataCategory.GEOGRAPHIC, recommended="choropleth")


def format_stock_esg(data: Any) -> Dict[str, Any]:
    """
    Format get_stock_esg response to viz-json table format.

    Builds two row groups: summary ESG scores first, then the detailed flag data.

    Args:
        data: API response dict with top-level scores and nested 'data' dict of flags

    Returns:
        Dict with 'table' and 'chartHints' keys
    """
    if not isinstance(data, dict):
        table = {
            "type": "table",
            "title": "ESG Score",
            "data": {
                "headers": ["Message"],
                "rows": [["No ESG data available"]],
            },
        }
        return with_chart_hints(table, DataCategory.KEY_VALUE)

    symbol = data.get("symbol", "Unknown")
    rows: List[List[str]] = []

    score_fields = [
        ("totalESGScore", "Total ESG Score"),
        ("environmentScore", "Environment Score"),
        ("socialScore", "Social Score"),
        ("governanceScore", "Governance Score"),
    ]
    rows.append(["--- Summary Scores ---", ""])
    for key, label in score_fields:
        value = data.get(key)
        rows.append([label, f"{value:.4f}" if isinstance(value, float) else str(value or "-")])

    detail: Any = data.get("data", {})
    if isinstance(detail, dict) and detail:
        rows.append(["--- ESG Detail Flags ---", ""])
        for k, v in detail.items():
            if v is None:
                display = "-"
            elif isinstance(v, bool):
                display = "Yes" if v else "No"
            else:
                display = str(v)
            rows.append([k, display])

    if not rows:
        table = {
            "type": "table",
            "title": f"ESG Score - {symbol}",
            "data": {
                "headers": ["Message"],
                "rows": [["No ESG data available"]],
            },
        }
        return with_chart_hints(table, DataCategory.KEY_VALUE)

    table = {
        "type": "table",
        "title": f"ESG Score - {symbol}",
        "data": {
            "headers": ["Field", "Value"],
            "rows": rows,
        },
    }
    return with_chart_hints(table, DataCategory.METRICS)


def format_stock_historical_esg(data: Any) -> Dict[str, Any]:
    """
    Format get_stock_historical_esg response to viz-json table format.

    Args:
        data: API response dict with 'symbol' and 'data' list of period ESG entries

    Returns:
        Dict with 'table' and 'chartHints' keys
    """
    items = _extract_data_list(data)
    symbol = data.get("symbol", "Unknown") if isinstance(data, dict) else "Unknown"

    if not items:
        table = {
            "type": "table",
            "title": f"Historical ESG - {symbol}",
            "data": {
                "headers": ["Message"],
                "rows": [["No historical ESG data available"]],
            },
        }
        return with_chart_hints(table, DataCategory.KEY_VALUE)

    preferred_columns = [
        "period", "totalESGScore", "environmentScore", "socialScore", "governanceScore",
    ]
    excluded_fields = {"data"}

    table = _build_table(
        items, preferred_columns, excluded_fields,
        f"Historical ESG - {symbol} ({len(items)} periods)",
    )
    return with_chart_hints(table, DataCategory.TIME_SERIES, recommended="line")


def format_stock_earnings_quality_score(data: Any) -> Dict[str, Any]:
    """
    Format get_stock_earnings_quality_score response to viz-json table format.

    Args:
        data: API response dict with 'symbol', 'freq', and 'data' list of period scores

    Returns:
        Dict with 'table' and 'chartHints' keys
    """
    items = _extract_data_list(data)
    symbol = data.get("symbol", "Unknown") if isinstance(data, dict) else "Unknown"
    freq = data.get("freq", "") if isinstance(data, dict) else ""
    freq_label = f" ({freq})" if freq else ""

    if not items:
        table = {
            "type": "table",
            "title": f"Earnings Quality Score - {symbol}{freq_label}",
            "data": {
                "headers": ["Message"],
                "rows": [["No earnings quality score data available"]],
            },
        }
        return with_chart_hints(table, DataCategory.KEY_VALUE)

    preferred_columns = [
        "period", "letterScore", "score",
        "profitability", "growth", "leverage", "cashGenerationCapitalAllocation",
    ]
    table = _build_table(
        items, preferred_columns, set(),
        f"Earnings Quality Score - {symbol}{freq_label} ({len(items)} periods)",
    )
    return with_chart_hints(table, DataCategory.TIME_SERIES, recommended="line")


def format_covid19_us_data(data: Any) -> Dict[str, Any]:
    """
    Format get_covid19_us_data response to viz-json table format.

    Args:
        data: API response dict with 'data' list of state-level COVID stats

    Returns:
        Dict with 'table' and 'chartHints' keys
    """
    items = _extract_data_list(data)

    if not items:
        table = {
            "type": "table",
            "title": "COVID-19 US Data",
            "data": {
                "headers": ["Message"],
                "rows": [["No COVID-19 data available"]],
            },
        }
        return with_chart_hints(table, DataCategory.KEY_VALUE)

    preferred_columns = ["state", "case", "death", "updated"]
    table = _build_table(
        items, preferred_columns, set(),
        f"COVID-19 US Data ({len(items)} states)",
        datetime_columns={"updated"},
    )
    return with_chart_hints(table, DataCategory.COMPARISON)


def format_fda_advisory_committee_calendar(data: Any) -> Dict[str, Any]:
    """
    Format get_fda_advisory_committee_calendar response to viz-json table format.

    Args:
        data: API response dict with 'data' list of FDA calendar events

    Returns:
        Dict with 'table' and 'chartHints' keys
    """
    items = _extract_data_list(data)

    if not items:
        table = {
            "type": "table",
            "title": "FDA Advisory Committee Calendar",
            "data": {
                "headers": ["Message"],
                "rows": [["No FDA advisory committee events available"]],
            },
        }
        return with_chart_hints(table, DataCategory.KEY_VALUE)

    preferred_columns = ["eventDescription", "fromDate", "toDate", "url"]
    table = _build_table(
        items, preferred_columns, set(),
        f"FDA Advisory Committee Calendar ({len(items)} events)",
        date_columns={"fromDate", "toDate"},
    )
    return with_chart_hints(table, DataCategory.KEY_VALUE)


def format_stock_uspto_patent(data: Any) -> Dict[str, Any]:
    """
    Format get_stock_uspto_patent response to viz-json table format.

    Args:
        data: API response dict with 'symbol' and 'data' list of USPTO patent filings

    Returns:
        Dict with 'table' and 'chartHints' keys
    """
    items = _extract_data_list(data)
    symbol = data.get("symbol", "Unknown") if isinstance(data, dict) else "Unknown"

    if not items:
        table = {
            "type": "table",
            "title": f"USPTO Patents - {symbol}",
            "data": {
                "headers": ["Message"],
                "rows": [["No patent data available"]],
            },
        }
        return with_chart_hints(table, DataCategory.KEY_VALUE)

    preferred_columns = [
        "filingDate", "description", "patentNumber", "patentType",
        "filingStatus", "applicationNumber", "publicationDate",
    ]
    excluded_fields = {"url", "companyFilingName"}

    table = _build_table(
        items, preferred_columns, excluded_fields,
        f"USPTO Patents - {symbol} ({len(items)} patents)",
        date_columns={"filingDate", "publicationDate"},
    )
    return with_chart_hints(table, DataCategory.KEY_VALUE)


def format_company_h1b_visa_application(data: Any) -> Dict[str, Any]:
    """
    Format get_company_h1b_visa_application response to viz-json table format.

    Args:
        data: API response dict with 'symbol' and 'data' list of H1B visa applications

    Returns:
        Dict with 'table' and 'chartHints' keys
    """
    items = _extract_data_list(data)
    symbol = data.get("symbol", "Unknown") if isinstance(data, dict) else "Unknown"

    if not items:
        table = {
            "type": "table",
            "title": f"H1B Visa Applications - {symbol}",
            "data": {
                "headers": ["Message"],
                "rows": [["No H1B visa application data available"]],
            },
        }
        return with_chart_hints(table, DataCategory.KEY_VALUE)

    preferred_columns = [
        "receivedDate", "jobTitle", "wageLevel", "wageRangeFrom",
        "caseStatus", "visaClass", "worksiteCity", "worksiteState",
    ]
    excluded_fields = {
        "caseNumber", "h1bDependent", "wageUnitOfPay",
        "worksiteAddress", "worksiteCounty", "worksitePostalCode",
        "socCode", "employerName", "fullTimePosition", "symbol",
    }

    table = _build_table(
        items, preferred_columns, excluded_fields,
        f"H1B Visa Applications - {symbol} ({len(items)} applications)",
        date_columns={"beginDate", "endDate"},
    )
    return with_chart_hints(table, DataCategory.KEY_VALUE)


def format_company_lobbying(data: Any) -> Dict[str, Any]:
    """
    Format get_company_lobbying response to viz-json table format.

    Args:
        data: API response dict with 'symbol' and 'data' list of lobbying records

    Returns:
        Dict with 'table' and 'chartHints' keys
    """
    items = _extract_data_list(data)
    symbol = data.get("symbol", "Unknown") if isinstance(data, dict) else "Unknown"

    if not items:
        table = {
            "type": "table",
            "title": f"Company Lobbying - {symbol}",
            "data": {
                "headers": ["Message"],
                "rows": [["No lobbying data available"]],
            },
        }
        return with_chart_hints(table, DataCategory.KEY_VALUE)

    preferred_columns = ["year", "period", "expenses", "name", "documentUrl"]
    excluded_fields = {
        "clientId", "country", "date", "description",
        "houseregistrantId", "postedName", "registrantId",
        "senateId", "symbol",
    }

    rows_raw: List[List[str]] = []
    headers: List[str] = []

    if isinstance(items[0], dict):
        available_keys = set(items[0].keys())
        headers = [col for col in preferred_columns if col in available_keys]
        for key in items[0].keys():
            if key not in headers and key not in excluded_fields:
                headers.append(key)

    for item in items:
        if not isinstance(item, dict):
            rows_raw.append([str(item)])
            continue
        row = []
        for header in headers:
            value = item.get(header, "")
            if header == "year":
                row.append(_fmt_year(value))
            elif value is None:
                row.append("")
            elif header == "expenses" and isinstance(value, (int, float)):
                row.append(f"${value:,.0f}")
            elif isinstance(value, bool):
                row.append("Yes" if value else "No")
            elif isinstance(value, (list, dict)):
                try:
                    row.append(json.dumps(value))
                except (TypeError, ValueError):
                    row.append(str(value))
            else:
                row.append(str(value))
        rows_raw.append(row)

    table = {
        "type": "table",
        "title": f"Company Lobbying - {symbol} ({len(rows_raw)} records)",
        "data": {
            "headers": headers,
            "rows": rows_raw,
        },
    }
    return with_chart_hints(table, DataCategory.TIME_SERIES)


def format_company_usa_spending(data: Any) -> Dict[str, Any]:
    """
    Format get_company_usa_spending response to viz-json table format.

    Args:
        data: API response dict with 'symbol' and 'data' list of government contracts

    Returns:
        Dict with 'table' and 'chartHints' keys
    """
    items = _extract_data_list(data)
    symbol = data.get("symbol", "Unknown") if isinstance(data, dict) else "Unknown"

    if not items:
        table = {
            "type": "table",
            "title": f"USA Spending - {symbol}",
            "data": {
                "headers": ["Message"],
                "rows": [["No USA spending data available"]],
            },
        }
        return with_chart_hints(table, DataCategory.KEY_VALUE)

    preferred_columns = [
        "actionDate", "totalValue", "awardDescription",
        "awardingAgencyName", "recipientName",
    ]
    excluded_fields = {
        "awardingOfficeName", "awardingSubAgencyName", "country",
        "naicsCode", "performanceCity", "performanceCongressionalDistrict",
        "performanceCountry", "performanceCounty", "performanceEndDate",
        "performanceStartDate", "performanceState", "performanceZipCode",
        "permalink", "recipientParentName", "symbol",
    }

    rows_raw: List[List[str]] = []
    headers: List[str] = []

    if isinstance(items[0], dict):
        available_keys = set(items[0].keys())
        headers = [col for col in preferred_columns if col in available_keys]
        for key in items[0].keys():
            if key not in headers and key not in excluded_fields:
                headers.append(key)

    for item in items:
        if not isinstance(item, dict):
            rows_raw.append([str(item)])
            continue
        row = []
        for header in headers:
            value = item.get(header, "")
            if header in {"actionDate", "performanceStartDate", "performanceEndDate"}:
                row.append(_fmt_date(value))
            elif value is None:
                row.append("")
            elif header == "totalValue" and isinstance(value, (int, float)):
                row.append(f"${value:,.2f}")
            elif isinstance(value, bool):
                row.append("Yes" if value else "No")
            elif isinstance(value, (list, dict)):
                try:
                    row.append(json.dumps(value))
                except (TypeError, ValueError):
                    row.append(str(value))
            else:
                row.append(str(value))
        rows_raw.append(row)

    table = {
        "type": "table",
        "title": f"USA Spending - {symbol} ({len(rows_raw)} contracts)",
        "data": {
            "headers": headers,
            "rows": rows_raw,
        },
    }
    return with_chart_hints(table, DataCategory.KEY_VALUE)


def format_company_congressional_trading(data: Any) -> Dict[str, Any]:
    """
    Format get_company_congressional_trading response to viz-json table format.

    Args:
        data: API response dict with 'symbol' and 'data' list of congressional trades

    Returns:
        Dict with 'table' and 'chartHints' keys
    """
    items = _extract_data_list(data)
    symbol = data.get("symbol", "Unknown") if isinstance(data, dict) else "Unknown"

    if not items:
        table = {
            "type": "table",
            "title": f"Congressional Trading - {symbol}",
            "data": {
                "headers": ["Message"],
                "rows": [["No congressional trading data available"]],
            },
        }
        return with_chart_hints(table, DataCategory.KEY_VALUE)

    preferred_columns = [
        "transactionDate", "name", "position", "transactionType",
        "amountFrom", "amountTo", "symbol",
    ]
    excluded_fields = {"assetName", "filingDate", "ownerType"}

    table = _build_table(
        items, preferred_columns, excluded_fields,
        f"Congressional Trading - {symbol} ({len(items)} trades)",
        date_columns={"transactionDate", "filingDate"},
        dollar_columns={"amountFrom", "amountTo"},
    )
    return with_chart_hints(table, DataCategory.KEY_VALUE)


def format_company_bank_branch(data: Any) -> Dict[str, Any]:
    """
    Format get_company_bank_branch response to viz-json table format.

    Args:
        data: API response dict with 'symbol' and 'data' list of bank branches

    Returns:
        Dict with 'table' and 'chartHints' keys
    """
    items = _extract_data_list(data)
    symbol = data.get("symbol", "Unknown") if isinstance(data, dict) else "Unknown"

    if not items:
        table = {
            "type": "table",
            "title": f"Bank Branches - {symbol}",
            "data": {
                "headers": ["Message"],
                "rows": [["No bank branch data available"]],
            },
        }
        return with_chart_hints(table, DataCategory.KEY_VALUE)

    preferred_columns = ["branchId", "address", "state", "zipCode", "date"]
    table = _build_table(
        items, preferred_columns, set(),
        f"Bank Branches - {symbol} ({len(items)} branches)",
        date_columns={"date"},
    )
    return with_chart_hints(table, DataCategory.KEY_VALUE)
