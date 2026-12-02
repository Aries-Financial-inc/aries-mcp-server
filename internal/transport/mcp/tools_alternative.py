"""Alternative Data Tools for Finance.dev API.

This module contains tools for fetching alternative financial data including
ESG scores, supply chain, social sentiment, USPTO patents, lobbying activity,
H1B visa applications, USA spending, congressional trading, bank branches,
COVID-19 data, FDA calendar, investment themes, and earnings quality scores.
"""

from typing import Any, Dict, Optional

from internal.infra.observability import get_logger
from internal.transport.mcp.formatters.alternative import (
    format_company_bank_branch,
    format_company_congressional_trading,
    format_company_h1b_visa_application,
    format_company_lobbying,
    format_company_usa_spending,
    format_covid19_us_data,
    format_fda_advisory_committee_calendar,
    format_investment_theme,
    format_social_sentiment,
    format_stock_earnings_quality_score,
    format_stock_esg,
    format_stock_historical_esg,
    format_stock_uspto_patent,
    format_supply_chain,
)
from internal.transport.mcp.output_formats import format_output
from .filters import apply_filters
from .filter_utils import extract_list, replace_list
from .pagination import attach_pagination, fetch_all_pages, page_window
from .tools_common import api_request
from .server import mcp
from .tool_description_registry import tool_options
from .tools_error_handler import safe_tool

logger = get_logger(__name__)


@mcp.tool(**tool_options("get_social_sentiment"))
@safe_tool
async def get_social_sentiment(
    symbol: str,
    category: Optional[str] = None,
    sentiment: Optional[str] = None,
    output_type: int = 0,
) -> Dict[str, Any]:
    """
    Args:
        symbol: The trading symbol (e.g., AAPL, MSFT)
        category: CSV of source platforms (e.g. "reddit,twitter,stocktwits"); case-insensitive.
        sentiment: CSV (e.g. "positive,negative,neutral").
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    response = await api_request("GET", "/v1/stock/social-sentiment", params={"symbol": symbol})
    response.raise_for_status()
    data = response.json()
    items = extract_list(data)
    items = apply_filters(items, category=category, sentiment=sentiment,
                         fields_override={"category": ("source", "platform", "category")})
    data = replace_list(data, items)
    return format_output(format_social_sentiment(data), output_type)


@mcp.tool(**tool_options("get_investment_theme"))
@safe_tool
async def get_investment_theme(theme: str, output_type: int = 0) -> Dict[str, Any]:
    """
    Args:
        theme: The investment theme (Available themes: financialExchangesData, futureFood, 3dPrinting, ageingPopulation, ai, bigData, cloud, cyberSecurity, digitalisation, drones, fintech, founder, futureEntertainment, futureVehicles, gaming, globalCleanEnergy, globalWater, healthcareInnovation, hr, mobilePayment, organicFood, robotics, tobaccoAlcoholGambling, windEnergy )
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    response = await api_request("GET", "/v1/stock/investment-theme", params={"theme": theme})
    response.raise_for_status()
    data = response.json()
    return format_output(format_investment_theme(data), output_type)


@mcp.tool(**tool_options("get_supply_chain"))
@safe_tool
async def get_supply_chain(
    symbol: str,
    category: Optional[str] = None,
    page: Optional[int] = None,
    limit: Optional[int] = None,
    output_type: int = 0,
) -> Dict[str, Any]:
    """
    Args:
        symbol: The trading symbol (e.g., AAPL, MSFT)
        category: CSV of relationship types (e.g. "supplier,customer"); case-insensitive.
        page: Page number, from 1 (optional)
        limit: Rows per page, max 100 (optional)
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    fetched = await fetch_all_pages(path="/v1/stock/supply-chain", base_params={"symbol": symbol})
    rows = fetched.rows
    if category:
        # Rows carry the relationship as boolean flags (``supplier`` /
        # ``customer``), not as a single category string.
        wanted = {t.strip().lower() for t in category.split(",") if t.strip()}
        rows = [r for r in fetched.rows if any(r.get(flag) is True for flag in wanted)]
    window, meta = page_window(rows, page, limit)
    data = replace_list(fetched.raw_first_page, window)
    return format_output(attach_pagination(format_supply_chain(data), meta), output_type)


@mcp.tool(**tool_options("get_stock_esg"))
@safe_tool
async def get_stock_esg(symbol: str, output_type: int = 0) -> Dict[str, Any]:
    """
    Args:
        symbol: The trading symbol (e.g., AAPL, MSFT)
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    response = await api_request("GET", "/v1/stock/esg", params={"symbol": symbol})
    response.raise_for_status()
    data = response.json()
    return format_output(format_stock_esg(data), output_type)


@mcp.tool(**tool_options("get_stock_historical_esg"))
@safe_tool
async def get_stock_historical_esg(
    symbol: str,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    output_type: int = 0,
) -> Dict[str, Any]:
    """
    Args:
        symbol: The trading symbol (e.g., AAPL, MSFT)
        date_from: Lower bound on observation date (YYYY-MM-DD).
        date_to: Upper bound on observation date (YYYY-MM-DD).
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    response = await api_request("GET", "/v1/stock/historical-esg", params={"symbol": symbol})
    response.raise_for_status()
    data = response.json()
    items = extract_list(data)
    items = apply_filters(items, date_from=date_from, date_to=date_to,
                         fields_override={"date": ("date", "period", "asOfDate")})
    data = replace_list(data, items)
    return format_output(format_stock_historical_esg(data), output_type)


@mcp.tool(**tool_options("get_stock_earnings_quality_score"))
@safe_tool
async def get_stock_earnings_quality_score(symbol: str, freq: str, output_type: int = 0) -> Dict[str, Any]:
    """
    Args:
        symbol: The trading symbol (e.g., AAPL, MSFT)
        freq: Frequency of data - 'annual' or 'quarterly'
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    response = await api_request(
        "GET", "/v1/stock/earnings-quality-score", params={"symbol": symbol, "freq": freq}
    )
    response.raise_for_status()
    data = response.json()
    return format_output(format_stock_earnings_quality_score(data), output_type)


@mcp.tool(**tool_options("get_covid19_us_data"))
@safe_tool
async def get_covid19_us_data(
    category: Optional[str] = None,
    output_type: int = 0,
) -> Dict[str, Any]:
    """
    Args:
        category: CSV of US state codes / names to keep (case-insensitive).
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    response = await api_request("GET", "/v1/stock/covid19/us", params={})
    response.raise_for_status()
    data = response.json()
    items = extract_list(data)
    items = apply_filters(items, category=category,
                         fields_override={"category": ("state", "stateName", "stateCode", "category")})
    data = replace_list(data, items)
    return format_output(format_covid19_us_data(data), output_type)


@mcp.tool(**tool_options("get_fda_advisory_committee_calendar"))
@safe_tool
async def get_fda_advisory_committee_calendar(
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    output_type: int = 0,
) -> Dict[str, Any]:
    """
    Args:
        date_from: Lower bound on meeting date (YYYY-MM-DD).
        date_to: Upper bound on meeting date (YYYY-MM-DD).
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    response = await api_request("GET", "/v1/stock/fda-advisory-committee-calendar", params={})
    response.raise_for_status()
    data = response.json()
    items = extract_list(data)
    items = apply_filters(items, date_from=date_from, date_to=date_to,
                         fields_override={"date": ("date", "meetingDate", "scheduledDate")})
    data = replace_list(data, items)
    return format_output(format_fda_advisory_committee_calendar(data), output_type)


@mcp.tool(**tool_options("get_stock_uspto_patent"))
@safe_tool
async def get_stock_uspto_patent(
    symbol: str, from_date: str, to_date: str, output_type: int = 0
) -> Dict[str, Any]:
    """
    Args:
        symbol: The trading symbol (e.g., NVDA, AAPL)
        from_date: Start date in YYYY-MM-DD format (e.g., 2021-01-01)
        to_date: End date in YYYY-MM-DD format (e.g., 2021-12-31)
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    params = {"symbol": symbol, "from": from_date, "to": to_date}
    response = await api_request("GET", "/v1/stock/uspto-patent", params=params)
    response.raise_for_status()
    data = response.json()
    return format_output(format_stock_uspto_patent(data), output_type)


@mcp.tool(**tool_options("get_company_h1b_visa_application"))
@safe_tool
async def get_company_h1b_visa_application(
    symbol: str,
    from_date: str,
    to_date: str,
    page: Optional[int] = None,
    limit: Optional[int] = None,
    output_type: int = 0,
) -> Dict[str, Any]:
    """
    Args:
        symbol: The trading symbol (e.g., AAPL, MSFT)
        from_date: Start date in YYYY-MM-DD format (e.g., 2021-01-01)
        to_date: End date in YYYY-MM-DD format (e.g., 2021-12-31)
        page: Page number, from 1 (optional)
        limit: Rows per page, max 100 (optional)
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    params = {"symbol": symbol, "from": from_date, "to": to_date}
    response = await api_request("GET", "/v1/stock/visa-application", params=params)
    response.raise_for_status()
    data = response.json()
    items = data.get("data", [])
    window, meta = page_window(items, page, limit)
    formatted = format_company_h1b_visa_application({**data, "data": window})
    table = formatted.get("table")
    # The upstream caps its answer at 500 rows, so a full answer may be cut short.
    if isinstance(table, dict) and len(items) >= 500:
        table["title"] = (f"{table['title']} — the upstream returned 500 rows; "
                          "the window may be incomplete")
    return format_output(attach_pagination(formatted, meta), output_type)


@mcp.tool(**tool_options("get_company_lobbying"))
@safe_tool
async def get_company_lobbying(
    symbol: str, from_date: str, to_date: str, output_type: int = 0
) -> Dict[str, Any]:
    """
    Args:
        symbol: The trading symbol (e.g., AAPL, MSFT)
        from_date: Start date in YYYY-MM-DD format (e.g., 2021-01-01)
        to_date: End date in YYYY-MM-DD format (e.g., 2022-12-31)
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    params = {"symbol": symbol, "from": from_date, "to": to_date}
    response = await api_request("GET", "/v1/stock/lobbying", params=params)
    response.raise_for_status()
    data = response.json()
    return format_output(format_company_lobbying(data), output_type)


@mcp.tool(**tool_options("get_company_usa_spending"))
@safe_tool
async def get_company_usa_spending(
    symbol: str, from_date: str, to_date: str, output_type: int = 0
) -> Dict[str, Any]:
    """
    Args:
        symbol: The trading symbol (e.g., MSFT, AMZN)
        from_date: Start date in YYYY-MM-DD format (e.g., 2021-01-01)
        to_date: End date in YYYY-MM-DD format (e.g., 2025-03-01)
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    params = {"symbol": symbol, "from": from_date, "to": to_date}
    response = await api_request("GET", "/v1/stock/usa-spending", params=params)
    response.raise_for_status()
    data = response.json()
    return format_output(format_company_usa_spending(data), output_type)


@mcp.tool(**tool_options("get_company_congressional_trading"))
@safe_tool
async def get_company_congressional_trading(
    symbol: str, from_date: str, to_date: str, output_type: int = 0
) -> Dict[str, Any]:
    """
    Args:
        symbol: The trading symbol (e.g., AAPL, MSFT)
        from_date: Start date in YYYY-MM-DD format (e.g., 2020-01-01)
        to_date: End date in YYYY-MM-DD format (e.g., 2023-03-31)
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    params = {"symbol": symbol, "from": from_date, "to": to_date}
    response = await api_request("GET", "/v1/stock/congressional-trading", params=params)
    response.raise_for_status()
    data = response.json()
    return format_output(format_company_congressional_trading(data), output_type)


@mcp.tool(**tool_options("get_company_bank_branch"))
@safe_tool
async def get_company_bank_branch(symbol: str, output_type: int = 0) -> Dict[str, Any]:
    """
    Args:
        symbol: The trading symbol of the bank (e.g., JPM, BAC)
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    response = await api_request("GET", "/v1/stock/bank-branch", params={"symbol": symbol})
    response.raise_for_status()
    data = response.json()
    return format_output(format_company_bank_branch(data), output_type)
