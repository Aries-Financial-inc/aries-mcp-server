"""ETF Tools for Finance.dev API.

This module contains ETF-related tools including ETF profile, holdings,
sector exposure, and country exposure.
"""

from typing import Any, Dict, Optional

from internal.infra.observability import get_logger
from internal.transport.mcp.formatters.etf import (
    format_etf_country_exposure,
    format_etf_holdings,
    format_etf_profile,
    format_etf_sector_exposure,
)
from internal.transport.mcp.output_formats import format_output
from .filters import apply_filters
from .filter_utils import replace_list
from .pagination import fetch_all_pages
from .tools_common import api_request
from .tool_description_registry import tool_options
from .tools_error_handler import safe_tool
from .server import mcp

logger = get_logger(__name__)


@mcp.tool(**tool_options("get_etf_profile"))
@safe_tool
async def get_etf_profile(symbol: str, isin: Optional[str] = None, output_type: int = 0) -> Dict[str, Any]:
    """
    Args:
        symbol: The ETF symbol (e.g., SPY, QQQ)
        isin: ISIN identifier (optional) (e.g., US5949181045)
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    params = {"symbol": symbol}
    if isin:
        params["isin"] = isin
    response = await api_request("GET", "/v1/etf/profile", params=params if params else None)
    response.raise_for_status()
    data = response.json()
    return format_output(format_etf_profile(data), output_type)


@mcp.tool(**tool_options("get_etf_holdings"))
@safe_tool
async def get_etf_holdings(
    symbol: Optional[str],
    isin: Optional[str] = None,
    skip: Optional[int] = None,
    date: Optional[str] = None,
    min_weight: Optional[float] = None,
    sector: Optional[str] = None,
    symbol_contains: Optional[str] = None,
    output_type: int = 0,
) -> Dict[str, Any]:
    """
    Args:
        symbol: The ETF symbol (e.g., SPY, QQQ)
        isin: ISIN identifier (optional) (e.g., US5949181045)
        skip: Number of results to skip (optional)
        date: Date in YYYY-MM-DD format (optional)
        min_weight: Lower bound on holding weight (% of portfolio).
        sector: Sector filter on the holding (case-insensitive equality).
        symbol_contains: Case-insensitive substring on the holding's symbol.
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    params = {}
    if symbol:
        params["symbol"] = symbol
    if isin:
        params["isin"] = isin
    if skip:
        params["skip"] = skip
    if date:
        params["date"] = date

    fetched = await fetch_all_pages(
        path="/v1/etf/holdings",
        base_params=params,
        list_keys=("holdings", "data", "results", "items"),
    )
    items = apply_filters(
        fetched.rows,
        sector=sector,
        symbol_contains=symbol_contains,
        min_value=min_weight,  # reuse min_value range filter, override field
        fields_override={"value": ("percent", "weight", "percentage", "pct", "weightPct")},
    )
    data = replace_list(
        fetched.raw_first_page, items,
        keys=("holdings", "data", "results", "items"),
    )
    return format_output(format_etf_holdings(data), output_type)


@mcp.tool(**tool_options("get_etf_sector_exposure"))
@safe_tool
async def get_etf_sector_exposure(
    symbol: str,
    isin: Optional[str] = None,
    min_weight: Optional[float] = None,
    output_type: int = 0,
) -> Dict[str, Any]:
    """
    Args:
        symbol: The ETF symbol (e.g., SPY, QQQ)
        isin: ISIN identifier (optional) (e.g., US5949181045)
        min_weight: Lower bound on sector exposure weight (%).
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    params = {}
    if symbol:
        params["symbol"] = symbol
    if isin:
        params["isin"] = isin
    fetched = await fetch_all_pages(
        path="/v1/etf/sector",
        base_params=params,
        list_keys=("data", "sectorExposure"),
    )
    items = apply_filters(
        fetched.rows, min_value=min_weight,
        fields_override={"value": ("exposure", "weight", "percentage", "pct", "weightPct")},
    )
    data = replace_list(fetched.raw_first_page, items, keys=("data", "sectorExposure"))
    return format_output(format_etf_sector_exposure(data), output_type)


@mcp.tool(**tool_options("get_etf_country_exposure"))
@safe_tool
async def get_etf_country_exposure(
    symbol: str,
    isin: Optional[str] = None,
    min_weight: Optional[float] = None,
    output_type: int = 0,
) -> Dict[str, Any]:
    """
    Args:
        symbol: The ETF symbol (e.g., SPY, QQQ)
        isin: ISIN identifier (optional) (e.g., US5949181045)
        min_weight: Lower bound on country exposure weight (%).
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    params = {}
    if symbol:
        params["symbol"] = symbol
    if isin:
        params["isin"] = isin
    fetched = await fetch_all_pages(
        path="/v1/etf/country",
        base_params=params,
        list_keys=("data", "countryExposure"),
    )
    items = apply_filters(
        fetched.rows, min_value=min_weight,
        fields_override={"value": ("exposure", "weight", "percentage", "pct", "weightPct")},
    )
    data = replace_list(fetched.raw_first_page, items, keys=("data", "countryExposure"))
    return format_output(format_etf_country_exposure(data), output_type)
