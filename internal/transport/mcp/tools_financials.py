"""Financials Tools for Finance.dev API.

This module contains financial-related tools including reported financials,
financial statements, revenue breakdown, ratios, short interest, and short volume.
"""

import asyncio
from datetime import date
from typing import Any, Dict, List, Optional
from urllib.parse import parse_qs, urlparse

from internal.infra.finance_api.http_context import record_upstream_truncation
from internal.infra.observability import get_logger
from internal.infra.mongo.client import get_mongo_pool
from internal.infra.mongo import pagination_cache
from internal.transport.mcp.output_formats import format_output
from internal.transport.mcp.formatters.financials import (
    format_reported_financials,
    format_financial_statements,
    format_income_statements,
    format_revenue_breakdown,
    format_financial_ratios,
    format_cash_flow_statements,
    format_short_interest,
    format_short_volume,
)
from .filters import apply_filters, apply_sort
from .filter_utils import extract_list, replace_list
from .pagination import fetch_all_pages, page_cap_note
from .pagination_cache import make_cache_key, paginated_fetch
from .tools_common import api_request, get_credentials_from_context, resolve_order
from .server import mcp
from .tool_description_registry import tool_options
from .tools_error_handler import safe_tool

logger = get_logger(__name__)


def _csv_periods(category: Optional[str]) -> set:
    return {p.strip().lower() for p in (category or "").split(",") if p.strip()}


def _reported_period(filing: Dict[str, Any]) -> str:
    # Upstream marks full-year (10-K) filings with quarter 0.
    return "annual" if filing.get("quarter") == 0 else "quarterly"


def _breakdown_period(filing: Dict[str, Any]) -> Optional[str]:
    # Rows carry no form/period field; 10-Q breakdowns are fiscal-YTD, so a
    # span under ~300 days is a quarterly filing, a full year is annual.
    b = filing.get("breakdown") or {}
    try:
        days = (date.fromisoformat(str(b["endDate"])[:10])
                - date.fromisoformat(str(b["startDate"])[:10])).days
    except (KeyError, TypeError, ValueError):
        return None
    return "annual" if days > 300 else "quarterly"


@mcp.tool(**tool_options("get_reported_financials"))
@safe_tool
async def get_reported_financials(
    symbol: Optional[str] = None,
    cik: Optional[str] = None,
    from_date: Optional[str] = None,
    to: Optional[str] = None,
    category: Optional[str] = None,
    output_type: int = 0,
) -> Dict[str, Any]:
    """
    Args:
        symbol: Stock symbol (optional, e.g., AAPL, MSFT)
        cik: CIK (optional)
        from_date: Start date in YYYY-MM-DD format (optional)
        to: End date in YYYY-MM-DD format (optional)
        category: CSV of report periods (e.g. "annual,quarterly,ttm"); case-insensitive.
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    params = {}
    params["symbol"] = symbol
    if cik:
        params["cik"] = cik
    if from_date:
        params["from"] = from_date
    if to:
        params["to"] = to
    periods = _csv_periods(category)
    # Upstream returns annual filings only unless `freq` is sent, and takes one
    # period per call, so each requested period is fetched and merged.
    freqs = sorted(periods & {"annual", "quarterly"})
    fetches = await asyncio.gather(*(
        fetch_all_pages(path="/v1/financials/reported",
                        base_params={**params, "freq": freq} if freq else params)
        for freq in freqs or [None]
    ))
    items = [row for fetched in fetches for row in fetched.rows]
    # Newest first, also for one fetch; the formatter shows the latest filing.
    items.sort(key=lambda f: str(f.get("endDate") or ""), reverse=True)
    if periods:
        items = [f for f in items if _reported_period(f) in periods]
    data = replace_list(fetches[0].raw_first_page, items)
    return format_output(format_reported_financials(data), output_type)


@mcp.tool(**tool_options("get_financial_statements"))
@safe_tool
async def get_financial_statements(
    symbol: str,
    statement: str,
    freq: str,
    preliminary: bool = False,
    page: int = 1,
    page_size: int = 50,
    output_type: int = 0,
) -> Dict[str, Any]:
    """
    Args:
        symbol: The trading symbol (e.g., AAPL, MSFT)
        statement: Statement type - "ic" (income statement), "bs" (balance sheet),
            or "cf" (cash flow statement)
        freq: Frequency of the statement - "annual" or "quarterly"
        page: Page number to return (default 1)
        page_size: Number of results per page (1-100, default 50)
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
        preliminary: Whether to include preliminary statements (default False)
    """
    symbol = symbol.strip().upper()
    page = max(1, page)
    page_size = max(1, min(page_size, 100))

    params = {
        "symbol": symbol,
        "freq": freq,
        "statement": statement,
        "preliminary": preliminary,
    }

    # Session-scoped cache key; statement / frequency / window are baked in so
    # distinct queries don't collide.
    _, _, mcp_session_id, user_session_id = await get_credentials_from_context()
    session_id = mcp_session_id or user_session_id or "anonymous"
    cache_key = pagination_cache.make_cache_key(
        session_id, "financial_statements", symbol, statement, freq,
    )

    pool = get_mongo_pool()

    # 1. Check cache (with page clamping)
    if pool is not None:
        cached = await pagination_cache.get_page_clamped(
            pool, cache_key, page, page_size
        )
        if cached is not None:
            return format_output(
                format_financial_statements(
                    cached["data"], symbol, statement=statement,
                    page=cached["page"], page_size=page_size, total=cached["total"],
                ),
                output_type,
            )

    # 2. Cache miss — the backend returns the full statement series in a single
    #    response (no server-side pagination), so fetch and cache it.
    response = await api_request("GET", "/v1/financials/statements", params=params)
    response.raise_for_status()
    data = response.json()
    inner = data.get("data", {}) if isinstance(data, dict) else {}
    # Newest period first, so the first page holds the latest statements.
    all_items: List[Dict[str, Any]] = apply_sort(inner.get("financials", []) or [], "period", "desc")

    # 3. Store full dataset in cache
    if pool is not None and all_items:
        await pagination_cache.put(pool, cache_key, all_items)

    # 4. Clamp page to valid range, then slice
    page_data, page, total = pagination_cache.clamp_page_slice(
        all_items, page, page_size
    )

    return format_output(
        format_financial_statements(
            page_data, symbol, statement=statement, page=page, page_size=page_size, total=total,
        ),
        output_type,
    )


@mcp.tool(**tool_options("get_revenue_breakdown"))
@safe_tool
async def get_revenue_breakdown(
    symbol: str,
    cik: Optional[str] = None,
    category: Optional[str] = None,
    output_type: int = 0,
) -> Dict[str, Any]:
    """
    Args:
        symbol: The trading symbol (e.g., AAPL, MSFT)
        cik: CIK (optional) (e.g., 0000320193)
        category: CSV of report periods (e.g. "annual,quarterly,ttm"); case-insensitive.
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    params = {}
    if symbol:
        params["symbol"] = symbol
    if cik:
        params["cik"] = cik
    fetched = await fetch_all_pages(path="/v1/financials/revenue-breakdown", base_params=params)
    items = fetched.rows
    periods = _csv_periods(category)
    if periods:
        items = [f for f in items if _breakdown_period(f) in periods]
    data = replace_list(fetched.raw_first_page, items)
    return format_output(format_revenue_breakdown(data), output_type)


@mcp.tool(**tool_options("get_financial_ratios"))
@safe_tool
async def get_financial_ratios(
    ticker: Optional[str] = None,
    ticker_from: Optional[str] = None,
    ticker_after: Optional[str] = None,
    ticker_to: Optional[str] = None,
    ticker_before: Optional[str] = None,
    cik: Optional[str] = None,
    ciks: Optional[str] = None,
    cik_from: Optional[str] = None,
    cik_after: Optional[str] = None,
    cik_to: Optional[str] = None,
    cik_before: Optional[str] = None,
    price: Optional[float] = None,
    price_min: Optional[float] = None,
    price_max: Optional[float] = None,
    price_above: Optional[float] = None,
    price_below: Optional[float] = None,
    average_volume: Optional[int] = None,
    average_volume_min: Optional[int] = None,
    average_volume_max: Optional[int] = None,
    market_cap: Optional[float] = None,
    market_cap_min: Optional[float] = None,
    market_cap_max: Optional[float] = None,
    eps: Optional[float] = None,
    eps_min: Optional[float] = None,
    eps_max: Optional[float] = None,
    pe_ratio: Optional[float] = None,
    pe_ratio_min: Optional[float] = None,
    pe_ratio_max: Optional[float] = None,
    pb_ratio: Optional[float] = None,
    pb_ratio_min: Optional[float] = None,
    pb_ratio_max: Optional[float] = None,
    ps_ratio: Optional[float] = None,
    ps_ratio_min: Optional[float] = None,
    ps_ratio_max: Optional[float] = None,
    pcf_ratio: Optional[float] = None,
    pcf_ratio_min: Optional[float] = None,
    pcf_ratio_max: Optional[float] = None,
    limit: Optional[int] = None,
    sort: Optional[str] = None,
    next: Optional[str] = None,
    output_type: int = 0
) -> Dict[str, Any]:
    """
    Args:
        ticker: Stock ticker symbol (single symbol only, e.g., AAPL) (optional)
        ticker_from: Start ticker range (e.g., A) (optional)
        ticker_after: Ticker after (e.g., A) (optional)
        ticker_to: End ticker range (e.g., Z) (optional)
        ticker_before: Ticker before (e.g., Z) (optional)
        cik: Single CIK identifier (optional)
        ciks: Comma-separated list of CIKs (optional)
        cik_from: Start CIK range (optional)
        cik_after: CIK after (optional)
        cik_to: End CIK range (optional)
        cik_before: CIK before (optional)
        price: Specific price value (optional)
        price_min: Minimum price (e.g., 10) (optional)
        price_max: Maximum price (e.g., 500) (optional)
        price_above: Price above threshold (optional)
        price_below: Price below threshold (optional)
        average_volume: Specific average volume (optional)
        average_volume_min: Minimum average volume (e.g., 1000000) (optional)
        average_volume_max: Maximum average volume (optional)
        market_cap: Specific market cap (optional)
        market_cap_min: Minimum market cap (e.g., 1000000000) (optional)
        market_cap_max: Maximum market cap (optional)
        eps: Specific EPS value (optional)
        eps_min: Minimum EPS (e.g., 1) (optional)
        eps_max: Maximum EPS (optional)
        pe_ratio: Specific P/E ratio (optional)
        pe_ratio_min: Minimum P/E ratio (optional)
        pe_ratio_max: Maximum P/E ratio (e.g., 30) (optional)
        pb_ratio: Specific P/B ratio (optional)
        pb_ratio_min: Minimum P/B ratio (optional)
        pb_ratio_max: Maximum P/B ratio (optional)
        ps_ratio: Specific P/S ratio (optional)
        ps_ratio_min: Minimum P/S ratio (optional)
        ps_ratio_max: Maximum P/S ratio (optional)
        pcf_ratio: Specific P/CF ratio (optional)
        pcf_ratio_min: Minimum P/CF ratio (optional)
        pcf_ratio_max: Maximum P/CF ratio (optional)
        limit: Maximum number of results (optional, default: 100)
        sort: Field to sort by (optional, default: ticker)
        next: Pagination token for next page (optional)
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    params = {}
    
    if ticker:
        params["ticker"] = ticker
    if ticker_from:
        params["tickerFrom"] = ticker_from
    if ticker_after:
        params["tickerAfter"] = ticker_after
    if ticker_to:
        params["tickerTo"] = ticker_to
    if ticker_before:
        params["tickerBefore"] = ticker_before
    if cik:
        params["cik"] = cik
    if ciks:
        params["ciks"] = ciks
    if cik_from:
        params["cikFrom"] = cik_from
    if cik_after:
        params["cikAfter"] = cik_after
    if cik_to:
        params["cikTo"] = cik_to
    if cik_before:
        params["cikBefore"] = cik_before
    if price is not None:
        params["price"] = price
    if price_min is not None:
        params["priceMin"] = price_min
    if price_max is not None:
        params["priceMax"] = price_max
    if price_above is not None:
        params["priceAbove"] = price_above
    if price_below is not None:
        params["priceBelow"] = price_below
    if average_volume is not None:
        params["averageVolume"] = average_volume
    if average_volume_min is not None:
        params["averageVolumeMin"] = average_volume_min
    if average_volume_max is not None:
        params["averageVolumeMax"] = average_volume_max
    if market_cap is not None:
        params["marketCap"] = market_cap
    if market_cap_min is not None:
        params["marketCapMin"] = market_cap_min
    if market_cap_max is not None:
        params["marketCapMax"] = market_cap_max
    if eps is not None:
        params["eps"] = eps
    if eps_min is not None:
        params["epsMin"] = eps_min
    if eps_max is not None:
        params["epsMax"] = eps_max
    if pe_ratio is not None:
        params["peRatio"] = pe_ratio
    if pe_ratio_min is not None:
        params["peRatioMin"] = pe_ratio_min
    if pe_ratio_max is not None:
        params["peRatioMax"] = pe_ratio_max
    if pb_ratio is not None:
        params["pbRatio"] = pb_ratio
    if pb_ratio_min is not None:
        params["pbRatioMin"] = pb_ratio_min
    if pb_ratio_max is not None:
        params["pbRatioMax"] = pb_ratio_max
    if ps_ratio is not None:
        params["psRatio"] = ps_ratio
    if ps_ratio_min is not None:
        params["psRatioMin"] = ps_ratio_min
    if ps_ratio_max is not None:
        params["psRatioMax"] = ps_ratio_max
    if pcf_ratio is not None:
        params["pcfRatio"] = pcf_ratio
    if pcf_ratio_min is not None:
        params["pcfRatioMin"] = pcf_ratio_min
    if pcf_ratio_max is not None:
        params["pcfRatioMax"] = pcf_ratio_max
    if limit:
        params["limit"] = limit
    if sort:
        params["sort"] = sort
    if next:
        params["next"] = next

    response = await api_request("GET", "/v1/financials/ratios", params=params if params else None)
    response.raise_for_status()
    data = response.json()
    return format_output(format_financial_ratios(data), output_type)


@mcp.tool(**tool_options("get_cash_flow_statements"))
@safe_tool
async def get_cash_flow_statements(
    cik: Optional[str] = None,
    ciks: Optional[str] = None,
    cik_after: Optional[str] = None,
    cik_from: Optional[str] = None,
    cik_before: Optional[str] = None,
    cik_to: Optional[str] = None,
    period_end: Optional[str] = None,
    period_end_after: Optional[str] = None,
    period_end_from: Optional[str] = None,
    period_end_before: Optional[str] = None,
    period_end_to: Optional[str] = None,
    filing_date: Optional[str] = None,
    filing_date_after: Optional[str] = None,
    filing_date_from: Optional[str] = None,
    filing_date_before: Optional[str] = None,
    filing_date_to: Optional[str] = None,
    tickers: Optional[str] = None,
    tickers_all_of: Optional[str] = None,
    tickers_any_of: Optional[str] = None,
    fiscal_year: Optional[float] = None,
    fiscal_year_above: Optional[float] = None,
    fiscal_year_min: Optional[float] = None,
    fiscal_year_below: Optional[float] = None,
    fiscal_year_max: Optional[float] = None,
    fiscal_quarter: Optional[float] = None,
    fiscal_quarter_above: Optional[float] = None,
    fiscal_quarter_min: Optional[float] = None,
    fiscal_quarter_below: Optional[float] = None,
    fiscal_quarter_max: Optional[float] = None,
    timeframe: Optional[str] = None,
    timeframe_any_of: Optional[str] = None,
    limit: Optional[int] = None,
    sort: Optional[str] = None,
    next: Optional[str] = None,
    output_type: int = 0
) -> Dict[str, Any]:
    """
    Args:
        cik: Exact SEC CIK company identifier (e.g., 0000320193) (optional)
        ciks: Comma-separated CIKs (maps to cik.any_of) (optional)
        cik_after: CIK greater than (exclusive) (optional)
        cik_from: CIK greater than or equal (inclusive) (optional)
        cik_before: CIK less than (exclusive) (optional)
        cik_to: CIK less than or equal (inclusive) (optional)
        period_end: Exact fiscal period-end date in YYYY-MM-DD format (optional)
        period_end_after: Period-end after this date, exclusive (optional)
        period_end_from: Period-end on or after this date, inclusive (optional)
        period_end_before: Period-end before this date, exclusive (optional)
        period_end_to: Period-end on or before this date, inclusive (optional)
        filing_date: Exact filing date in YYYY-MM-DD format (optional)
        filing_date_after: Filing date after this date, exclusive (optional)
        filing_date_from: Filing date on or after this date, inclusive (optional)
        filing_date_before: Filing date before this date, exclusive (optional)
        filing_date_to: Filing date on or before this date, inclusive (optional)
        tickers: Ticker symbol filter (e.g., AAPL) (optional)
        tickers_all_of: Return records that include all listed tickers (optional)
        tickers_any_of: Return records that include at least one listed ticker (optional)
        fiscal_year: Exact fiscal year (e.g., 2024) (optional)
        fiscal_year_above: Fiscal year greater than (exclusive) (optional)
        fiscal_year_min: Fiscal year greater than or equal (inclusive) (optional)
        fiscal_year_below: Fiscal year less than (exclusive) (optional)
        fiscal_year_max: Fiscal year less than or equal (inclusive) (optional)
        fiscal_quarter: Exact fiscal quarter - 1, 2, 3, or 4 (optional)
        fiscal_quarter_above: Fiscal quarter greater than (exclusive) (optional)
        fiscal_quarter_min: Fiscal quarter greater than or equal (inclusive) (optional)
        fiscal_quarter_below: Fiscal quarter less than (exclusive) (optional)
        fiscal_quarter_max: Fiscal quarter less than or equal (inclusive) (optional)
        timeframe: Reporting timeframe - 'quarterly' or 'annual' (optional)
        timeframe_any_of: Return records matching at least one listed timeframe (optional)
        limit: Maximum number of results per page (optional)
        sort: Comma-separated sort columns with .asc/.desc (default: period_end.asc) (optional)
        next: Pagination cursor from the previous response (optional)
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    params = {}

    if cik:
        params["cik"] = cik
    if ciks:
        params["ciks"] = ciks
    if cik_after:
        params["cikAfter"] = cik_after
    if cik_from:
        params["cikFrom"] = cik_from
    if cik_before:
        params["cikBefore"] = cik_before
    if cik_to:
        params["cikTo"] = cik_to
    if period_end:
        params["periodEnd"] = period_end
    if period_end_after:
        params["periodEndAfter"] = period_end_after
    if period_end_from:
        params["periodEndFrom"] = period_end_from
    if period_end_before:
        params["periodEndBefore"] = period_end_before
    if period_end_to:
        params["periodEndTo"] = period_end_to
    if filing_date:
        params["filingDate"] = filing_date
    if filing_date_after:
        params["filingDateAfter"] = filing_date_after
    if filing_date_from:
        params["filingDateFrom"] = filing_date_from
    if filing_date_before:
        params["filingDateBefore"] = filing_date_before
    if filing_date_to:
        params["filingDateTo"] = filing_date_to
    if tickers:
        params["tickers"] = tickers
    if tickers_all_of:
        params["tickersAllOf"] = tickers_all_of
    if tickers_any_of:
        params["tickersAnyOf"] = tickers_any_of
    if fiscal_year is not None:
        params["fiscalYear"] = fiscal_year
    if fiscal_year_above is not None:
        params["fiscalYearAbove"] = fiscal_year_above
    if fiscal_year_min is not None:
        params["fiscalYearMin"] = fiscal_year_min
    if fiscal_year_below is not None:
        params["fiscalYearBelow"] = fiscal_year_below
    if fiscal_year_max is not None:
        params["fiscalYearMax"] = fiscal_year_max
    if fiscal_quarter is not None:
        params["fiscalQuarter"] = fiscal_quarter
    if fiscal_quarter_above is not None:
        params["fiscalQuarterAbove"] = fiscal_quarter_above
    if fiscal_quarter_min is not None:
        params["fiscalQuarterMin"] = fiscal_quarter_min
    if fiscal_quarter_below is not None:
        params["fiscalQuarterBelow"] = fiscal_quarter_below
    if fiscal_quarter_max is not None:
        params["fiscalQuarterMax"] = fiscal_quarter_max
    if timeframe:
        params["timeframe"] = timeframe
    if timeframe_any_of:
        params["timeframeAnyOf"] = timeframe_any_of
    if limit:
        params["limit"] = limit
    if sort:
        params["sort"] = sort
    if next:
        params["next"] = next

    response = await api_request("GET", "/v1/financials/cash-flow-statements", params=params if params else None)
    response.raise_for_status()
    data = response.json()
    return format_output(format_cash_flow_statements(data), output_type)


_INCOME_STATEMENTS_API_LIMIT = 100   # rows per upstream request
_INCOME_STATEMENTS_MAX_PAGES = 50    # cap upstream round-trips (<= 5000 rows)


def _next_cursor_from_url(next_url: Optional[str]) -> Optional[str]:
    """Extract the ``next`` cursor token from a backend ``nextUrl``."""
    if not next_url:
        return None
    values = parse_qs(urlparse(next_url).query).get("next")
    return values[0] if values else None


@mcp.tool(**tool_options("get_income_statements"))
@safe_tool
async def get_income_statements(
    cik: Optional[str] = None,
    ciks: Optional[str] = None,
    cik_after: Optional[str] = None,
    cik_from: Optional[str] = None,
    cik_before: Optional[str] = None,
    cik_to: Optional[str] = None,
    period_end: Optional[str] = None,
    period_end_after: Optional[str] = None,
    period_end_from: Optional[str] = None,
    period_end_before: Optional[str] = None,
    period_end_to: Optional[str] = None,
    filing_date: Optional[str] = None,
    filing_date_after: Optional[str] = None,
    filing_date_from: Optional[str] = None,
    filing_date_before: Optional[str] = None,
    filing_date_to: Optional[str] = None,
    tickers: Optional[str] = None,
    tickers_all_of: Optional[str] = None,
    tickers_any_of: Optional[str] = None,
    fiscal_year: Optional[float] = None,
    fiscal_year_above: Optional[float] = None,
    fiscal_year_min: Optional[float] = None,
    fiscal_year_below: Optional[float] = None,
    fiscal_year_max: Optional[float] = None,
    fiscal_quarter: Optional[float] = None,
    fiscal_quarter_above: Optional[float] = None,
    fiscal_quarter_min: Optional[float] = None,
    fiscal_quarter_below: Optional[float] = None,
    fiscal_quarter_max: Optional[float] = None,
    timeframe: Optional[str] = None,
    timeframe_any_of: Optional[str] = None,
    sort: Optional[str] = None,
    order: Optional[str] = None,
    page: Optional[int] = None,
    limit: Optional[int] = None,
    output_type: int = 0,
) -> Dict[str, Any]:
    """
    Args:
        cik: Exact SEC CIK company identifier (e.g., 0000320193) (optional)
        ciks: Comma-separated CIKs (maps to cik.any_of) (optional)
        cik_after: CIK greater than (exclusive) (optional)
        cik_from: CIK greater than or equal (inclusive) (optional)
        cik_before: CIK less than (exclusive) (optional)
        cik_to: CIK less than or equal (inclusive) (optional)
        period_end: Exact fiscal period-end date in YYYY-MM-DD format (optional)
        period_end_after: Period-end after this date, exclusive (optional)
        period_end_from: Period-end on or after this date, inclusive (optional)
        period_end_before: Period-end before this date, exclusive (optional)
        period_end_to: Period-end on or before this date, inclusive (optional)
        filing_date: Exact filing date in YYYY-MM-DD format (optional)
        filing_date_after: Filing date after this date, exclusive (optional)
        filing_date_from: Filing date on or after this date, inclusive (optional)
        filing_date_before: Filing date before this date, exclusive (optional)
        filing_date_to: Filing date on or before this date, inclusive (optional)
        tickers: Ticker symbol filter (e.g., AAPL) (optional)
        tickers_all_of: Return records that include all listed tickers (optional)
        tickers_any_of: Return records that include at least one listed ticker (optional)
        fiscal_year: Exact fiscal year (e.g., 2024) (optional)
        fiscal_year_above: Fiscal year greater than (exclusive) (optional)
        fiscal_year_min: Fiscal year greater than or equal (inclusive) (optional)
        fiscal_year_below: Fiscal year less than (exclusive) (optional)
        fiscal_year_max: Fiscal year less than or equal (inclusive) (optional)
        fiscal_quarter: Exact fiscal quarter - 1, 2, 3, or 4 (optional)
        fiscal_quarter_above: Fiscal quarter greater than (exclusive) (optional)
        fiscal_quarter_min: Fiscal quarter greater than or equal (inclusive) (optional)
        fiscal_quarter_below: Fiscal quarter less than (exclusive) (optional)
        fiscal_quarter_max: Fiscal quarter less than or equal (inclusive) (optional)
        timeframe: Reporting timeframe - 'quarterly' or 'annual' (optional)
        timeframe_any_of: Return records matching at least one listed timeframe (optional)
        sort: Comma-separated sort columns with .asc/.desc (optional). A bare asc or desc is read as order.
        order: Row order by period end, desc (newest first, default) or asc (optional)
        page: Page number for pagination (default: 1)
        limit: Number of results per page (default: 50, max: 100)
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    page = max(1, page) if page is not None else 1
    limit = max(1, min(limit, 100)) if limit is not None else 50

    params: Dict[str, Any] = {}
    if cik:
        params["cik"] = cik
    if ciks:
        params["ciks"] = ciks
    if cik_after:
        params["cikAfter"] = cik_after
    if cik_from:
        params["cikFrom"] = cik_from
    if cik_before:
        params["cikBefore"] = cik_before
    if cik_to:
        params["cikTo"] = cik_to
    if period_end:
        params["periodEnd"] = period_end
    if period_end_after:
        params["periodEndAfter"] = period_end_after
    if period_end_from:
        params["periodEndFrom"] = period_end_from
    if period_end_before:
        params["periodEndBefore"] = period_end_before
    if period_end_to:
        params["periodEndTo"] = period_end_to
    if filing_date:
        params["filingDate"] = filing_date
    if filing_date_after:
        params["filingDateAfter"] = filing_date_after
    if filing_date_from:
        params["filingDateFrom"] = filing_date_from
    if filing_date_before:
        params["filingDateBefore"] = filing_date_before
    if filing_date_to:
        params["filingDateTo"] = filing_date_to
    if tickers:
        params["tickers"] = tickers
    if tickers_all_of:
        params["tickersAllOf"] = tickers_all_of
    if tickers_any_of:
        params["tickersAnyOf"] = tickers_any_of
    if fiscal_year is not None:
        params["fiscalYear"] = fiscal_year
    if fiscal_year_above is not None:
        params["fiscalYearAbove"] = fiscal_year_above
    if fiscal_year_min is not None:
        params["fiscalYearMin"] = fiscal_year_min
    if fiscal_year_below is not None:
        params["fiscalYearBelow"] = fiscal_year_below
    if fiscal_year_max is not None:
        params["fiscalYearMax"] = fiscal_year_max
    if fiscal_quarter is not None:
        params["fiscalQuarter"] = fiscal_quarter
    if fiscal_quarter_above is not None:
        params["fiscalQuarterAbove"] = fiscal_quarter_above
    if fiscal_quarter_min is not None:
        params["fiscalQuarterMin"] = fiscal_quarter_min
    if fiscal_quarter_below is not None:
        params["fiscalQuarterBelow"] = fiscal_quarter_below
    if fiscal_quarter_max is not None:
        params["fiscalQuarterMax"] = fiscal_quarter_max
    if timeframe:
        params["timeframe"] = timeframe
    if timeframe_any_of:
        params["timeframeAnyOf"] = timeframe_any_of
    direction, sort = resolve_order(order, sort)
    if sort:
        params["sort"] = sort

    # The response can be huge, so walk the backend's nextUrl cursor once to
    # assemble the full result set, cache it keyed by the active filters, and
    # paginate client-side. page/limit slice the cached set; they are not part
    # of the cache key since the underlying dataset is the same.
    cache_key = make_cache_key(
        "income_statements", direction, *(f"{k}={params[k]}" for k in sorted(params))
    )

    async def _fetch() -> List[Any]:
        items: List[Any] = []
        cursor: Optional[str] = None
        for _ in range(_INCOME_STATEMENTS_MAX_PAGES):
            page_params = dict(params)
            page_params["limit"] = _INCOME_STATEMENTS_API_LIMIT
            if cursor:
                page_params["next"] = cursor
            resp = await api_request(
                "GET", "/v1/financials/income-statements", params=page_params
            )
            resp.raise_for_status()
            raw = resp.json()
            items.extend(raw.get("results", []) or [])
            cursor = _next_cursor_from_url(raw.get("nextUrl"))
            if not cursor:
                break
        else:
            record_upstream_truncation(
                pages_walked=_INCOME_STATEMENTS_MAX_PAGES, fetched_count=len(items),
            )
            logger.warning(
                "get_income_statements: hit max upstream pages (%d) - result "
                "set truncated; narrow the filters for completeness",
                _INCOME_STATEMENTS_MAX_PAGES,
            )
        items = items if sort else apply_sort(items, "periodEnd", direction)
        return items

    page_data, total, page = await paginated_fetch(
        base_key=cache_key,
        active_key=cache_key,
        page=page,
        limit=limit,
        fetch_fn=_fetch,
    )

    result = format_income_statements(page_data, page=page, page_size=limit, total=total)
    # Surface the upstream page cap in table.metadata (never a top-level key).
    note = page_cap_note()
    if note:
        result["table"].setdefault("metadata", {}).update({"truncated": True, "completeness": note})
    return format_output(result, output_type)


@mcp.tool(**tool_options("get_short_interest"))
@safe_tool
async def get_short_interest(
    ticker: Optional[str] = None,
    ticker_from: Optional[str] = None,
    ticker_to: Optional[str] = None,
    days_to_cover: Optional[float] = None,
    days_to_cover_min: Optional[float] = None,
    days_to_cover_max: Optional[float] = None,
    settlement_date: Optional[str] = None,
    settlement_date_from: Optional[str] = None,
    settlement_date_to: Optional[str] = None,
    avg_daily_volume: Optional[int] = None,
    avg_daily_volume_min: Optional[int] = None,
    avg_daily_volume_max: Optional[int] = None,
    limit: Optional[int] = None,
    sort: Optional[str] = None,
    next: Optional[str] = None,
    output_type: int = 0
) -> Dict[str, Any]:
    """
    Args:
        ticker: Stock ticker symbol (single symbol only, e.g., AAPL) (optional)
        ticker_from: Start ticker range (optional)
        ticker_to: End ticker range (optional)
        days_to_cover: Specific days to cover value (optional)
        days_to_cover_min: Minimum days to cover (optional)
        days_to_cover_max: Maximum days to cover (optional)
        settlement_date: Specific settlement date in YYYY-MM-DD format (optional)
        settlement_date_from: Start settlement date in YYYY-MM-DD format (e.g., 2024-01-01) (optional)
        settlement_date_to: End settlement date in YYYY-MM-DD format (e.g., 2025-01-01) (optional)
        avg_daily_volume: Specific average daily volume (optional)
        avg_daily_volume_min: Minimum average daily volume (optional)
        avg_daily_volume_max: Maximum average daily volume (optional)
        limit: Maximum number of results (optional, default: 100)
        sort: Field to sort by (optional, default: settlement_date)
        next: Pagination token for next page (optional)
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    params = {}
    
    if ticker:
        params["ticker"] = ticker
    if ticker_from:
        params["tickerFrom"] = ticker_from
    if ticker_to:
        params["tickerTo"] = ticker_to
    if days_to_cover is not None:
        params["daysToCover"] = days_to_cover
    if days_to_cover_min is not None:
        params["daysToCoverMin"] = days_to_cover_min
    if days_to_cover_max is not None:
        params["daysToCoverMax"] = days_to_cover_max
    if settlement_date:
        params["settlementDate"] = settlement_date
    if settlement_date_from:
        params["settlementDateFrom"] = settlement_date_from
    if settlement_date_to:
        params["settlementDateTo"] = settlement_date_to
    if avg_daily_volume is not None:
        params["avgDailyVolume"] = avg_daily_volume
    if avg_daily_volume_min is not None:
        params["avgDailyVolumeMin"] = avg_daily_volume_min
    if avg_daily_volume_max is not None:
        params["avgDailyVolumeMax"] = avg_daily_volume_max
    if limit:
        params["limit"] = limit
    if sort:
        params["sort"] = sort
    if next:
        params["next"] = next

    response = await api_request("GET", "/v1/financials/short-interest", params=params if params else None)
    response.raise_for_status()
    data = response.json()
    return format_output(format_short_interest(data), output_type)


@mcp.tool(**tool_options("get_short_volume"))
@safe_tool
async def get_short_volume(
    ticker: Optional[str] = None,
    ticker_from: Optional[str] = None,
    ticker_to: Optional[str] = None,
    date: Optional[str] = None,
    dates: Optional[str] = None,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    short_volume_ratio: Optional[float] = None,
    short_volume_ratio_min: Optional[float] = None,
    short_volume_ratio_max: Optional[float] = None,
    total_volume: Optional[int] = None,
    total_volume_min: Optional[int] = None,
    total_volume_max: Optional[int] = None,
    limit: Optional[int] = None,
    sort: Optional[str] = None,
    next: Optional[str] = None,
    output_type: int = 0
) -> Dict[str, Any]:
    """
    Args:
        ticker: Stock ticker symbol (single symbol only, e.g., AAPL) (optional)
        ticker_from: Start ticker range (optional)
        ticker_to: End ticker range (optional)
        date: Specific date in YYYY-MM-DD format (optional)
        dates: Comma-separated list of dates in YYYY-MM-DD format (optional)
        date_from: Start date in YYYY-MM-DD format (e.g., 2024-01-01) (optional)
        date_to: End date in YYYY-MM-DD format (e.g., 2025-01-01) (optional)
        short_volume_ratio: Specific short volume ratio (optional)
        short_volume_ratio_min: Minimum short volume ratio (optional)
        short_volume_ratio_max: Maximum short volume ratio (optional)
        total_volume: Specific total volume (optional)
        total_volume_min: Minimum total volume (optional)
        total_volume_max: Maximum total volume (optional)
        limit: Maximum number of results (optional, default: 100)
        sort: Field to sort by (optional, default: date)
        next: Pagination token for next page (optional)
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    params = {}
    
    if ticker:
        params["ticker"] = ticker
    if ticker_from:
        params["tickerFrom"] = ticker_from
    if ticker_to:
        params["tickerTo"] = ticker_to
    if date:
        params["date"] = date
    if dates:
        params["dates"] = dates
    if date_from:
        params["dateFrom"] = date_from
    if date_to:
        params["dateTo"] = date_to
    if short_volume_ratio is not None:
        params["shortVolumeRatio"] = short_volume_ratio
    if short_volume_ratio_min is not None:
        params["shortVolumeRatioMin"] = short_volume_ratio_min
    if short_volume_ratio_max is not None:
        params["shortVolumeRatioMax"] = short_volume_ratio_max
    if total_volume is not None:
        params["totalVolume"] = total_volume
    if total_volume_min is not None:
        params["totalVolumeMin"] = total_volume_min
    if total_volume_max is not None:
        params["totalVolumeMax"] = total_volume_max
    if limit:
        params["limit"] = limit
    if sort:
        params["sort"] = sort
    if next:
        params["next"] = next

    response = await api_request("GET", "/v1/financials/short-volume", params=params if params else None)
    response.raise_for_status()
    data = response.json()
    return format_output(format_short_volume(data), output_type)
