"""Ownership Tools for Finance.dev API.

This module contains ownership-related tools including ownership data,
fund ownership, insider transactions, and institutional portfolio.
"""

from typing import Any, Dict, List, Optional

from internal.infra.observability import get_logger
from internal.transport.mcp.formatters.ownership import (
    format_ownership_data,
    format_fund_ownership,
    format_insider_transactions,
    format_institutional_portfolio,
    format_institutional_ownership,
)
from internal.transport.mcp.output_formats import format_output
from .filters import apply_filters
from .filter_utils import replace_list
from .pagination import fetch_all_pages
from .pagination_cache import make_cache_key, paginated_fetch
from .tool_contract import build_error_envelope
from .tools_common import (
    api_request,
    format_error_response,
    get_cik_for_symbol,
    get_cik_for_symbol_alpha_vantage,
    get_symbol_cusip,
)
from .tool_description_registry import tool_options
from .tools_error_handler import safe_tool
from .server import mcp

logger = get_logger(__name__)

_INSIDER_SIDE_CODES = {"BUY": "P", "SELL": "S"}


def _insider_value(t: Dict[str, Any]) -> float:
    try:
        return abs(float(t.get("change") or 0)) * float(t.get("transactionPrice") or 0)
    except (TypeError, ValueError):
        return 0.0


@mcp.tool(**tool_options("get_ownership_data"))
@safe_tool
async def get_ownership_data(
    symbol: str,
    limit: int = 20,
    min_value: Optional[float] = None,
    sort_by: Optional[str] = None,
    sort_order: Optional[str] = None,
    output_type: int = 0,
) -> Dict[str, Any]:
    """
    Args:
        symbol: The trading symbol (e.g., AAPL, MSFT)
        limit: Default is 20, maximum number of results
        min_value: Lower bound on shares held.
        sort_by: Field name to sort by (e.g. "share", "change").
        sort_order: 'asc' or 'desc'.
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    fetched = await fetch_all_pages(
        path="/v1/ownership/data",
        base_params={"symbol": symbol, "limit": limit},
        list_keys=("ownership", "data", "results", "items"),
    )
    items = apply_filters(
        fetched.rows, min_value=min_value, sort_by=sort_by, sort_order=sort_order,
        # Rows carry share counts only (no USD value), so min_value bounds `share`.
        fields_override={"value": ("value", "marketValue", "share")},
    )
    data = replace_list(
        fetched.raw_first_page, items,
        keys=("ownership", "data", "results", "items"),
    )
    return format_output(format_ownership_data(data), output_type)


@mcp.tool(**tool_options("get_fund_ownership"))
@safe_tool
async def get_fund_ownership(
    symbol: str,
    limit: int = 20,
    min_value: Optional[float] = None,
    sort_by: Optional[str] = None,
    sort_order: Optional[str] = None,
    output_type: int = 0,
) -> Dict[str, Any]:
    """
    Args:
        symbol: The trading symbol (e.g., AAPL, MSFT)
        limit: Default is 20, maximum number of results
        min_value: Lower bound on shares held.
        sort_by: Field name to sort by (e.g. "share", "change").
        sort_order: 'asc' or 'desc'.
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    fetched = await fetch_all_pages(
        path="/v1/ownership/fund",
        base_params={"symbol": symbol, "limit": limit},
        list_keys=("ownership", "data", "results", "items"),
    )
    items = apply_filters(
        fetched.rows, min_value=min_value, sort_by=sort_by, sort_order=sort_order,
        # Rows carry share counts only (no USD value), so min_value bounds `share`.
        fields_override={"value": ("value", "marketValue", "share")},
    )
    data = replace_list(
        fetched.raw_first_page, items,
        keys=("ownership", "data", "results", "items"),
    )
    return format_output(format_fund_ownership(data), output_type)


@mcp.tool(**tool_options("get_insider_transactions"))
@safe_tool
async def get_insider_transactions(
    symbol: str,
    page: int = 1,
    page_size: int = 50,
    transaction_date_from: Optional[str] = None,
    transaction_date_to: Optional[str] = None,
    filing_date_from: Optional[str] = None,
    filing_date_to: Optional[str] = None,
    side: Optional[str] = None,
    min_value: Optional[float] = None,
    category: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Args:
        symbol: The trading symbol (e.g., AAPL, MSFT)
        page: Page number to return (default 1)
        page_size: Number of results per page (1-100, default 50)
        transaction_date_from: Filter by transaction date start in YYYY-MM-DD format (optional)
        transaction_date_to: Filter by transaction date end in YYYY-MM-DD format (optional)
        filing_date_from: Filter by filing date start in YYYY-MM-DD format (optional)
        filing_date_to: Filter by filing date end in YYYY-MM-DD format (optional)
        side: BUY or SELL (open-market purchase or sale); raw Form 4 codes also accepted.
        min_value: Lower bound on transaction value (|change| x price, USD).
        category: Officer title filter (CSV, e.g. "CEO,CFO"); applied only when rows carry titles.
    """
    symbol = symbol.strip().upper()
    page = max(1, page)
    page_size = max(1, min(page_size, 100))

    # Transaction-date range is applied server-side (API `from`/`to`).
    params: Dict[str, Any] = {"symbol": symbol}
    if transaction_date_from:
        params["from"] = transaction_date_from
    if transaction_date_to:
        params["to"] = transaction_date_to

    # The server-side range changes the fetched dataset, so key the base cache
    # on it to avoid window collisions.
    base_parts = [
        "insider_transactions",
        symbol,
        f"td:{transaction_date_from or ''}-{transaction_date_to or ''}",
    ]
    base_key = make_cache_key(*base_parts)

    async def _fetch() -> List[Any]:
        resp = await api_request("GET", "/v1/ownership/insider-transactions", params=params)
        resp.raise_for_status()
        data = resp.json()
        if isinstance(data, list):
            return data
        if isinstance(data, dict):
            return data.get("transactions") or data.get("data") or data.get("results") or []
        return []

    # Filing-date range + side/min_value/category run client-side before
    # pagination so totals reflect the filtered set.
    has_filing_filter = bool(filing_date_from or filing_date_to)
    has_extra_filters = (
        has_filing_filter or side is not None or min_value is not None or category is not None
    )

    def _filter(items: List[Any]) -> List[Any]:
        out = items
        if has_filing_filter:
            filtered: List[Dict[str, Any]] = []
            for t in out:
                fd = t.get("filingDate", "")
                if filing_date_from and fd < filing_date_from:
                    continue
                if filing_date_to and fd > filing_date_to:
                    continue
                filtered.append(t)
            out = filtered
        if side is not None:
            # Rows carry the SEC Form 4 code, not a direction: BUY/SELL map to
            # open-market purchase (P) / sale (S); raw codes pass through.
            code = side.strip().upper()
            code = _INSIDER_SIDE_CODES.get(code, code)
            out = [t for t in out if str(t.get("transactionCode") or "").upper() == code]
        if min_value is not None:
            # No value field upstream: value = |change| x transactionPrice.
            out = [t for t in out if _insider_value(t) >= min_value]
        if category is not None:
            # Upstream rows carry no officer title today; with nothing to match
            # on, filtering would drop every row, so skip it.
            title_fields = ("officerTitle", "role", "position")
            if any(t.get(f) for t in out for f in title_fields):
                wanted = [c.strip().upper() for c in category.split(",") if c.strip()]
                out = [
                    t for t in out
                    if any(w in " ".join(str(t.get(f) or "") for f in title_fields).upper()
                           for w in wanted)
                ]
        return out

    # Include client-side filters in the active cache key so pre/post-filter
    # responses don't collide in the shared cache.
    active_parts = list(base_parts)
    if has_extra_filters:
        active_parts.append(f"fd:{filing_date_from or ''}-{filing_date_to or ''}")
        for label, val in (("s", side), ("mv", min_value), ("c", category)):
            if val is not None:
                active_parts.append(f"{label}:{val}")
    active_key = make_cache_key(*active_parts) if has_extra_filters else base_key

    page_data, total, page = await paginated_fetch(
        base_key=base_key,
        active_key=active_key,
        page=page,
        limit=page_size,
        fetch_fn=_fetch,
        filter_fn=_filter if has_extra_filters else None,
    )

    return format_insider_transactions(
        page_data,
        page=page,
        page_size=page_size,
        total=total,
    )


@mcp.tool(**tool_options("get_institutional_portfolio"))
@safe_tool
async def get_institutional_portfolio(
    symbol: str,
    from_date: Optional[str] = None,
    to_date: Optional[str] = None,
    min_value: Optional[float] = None,
    output_type: int = 0,
    cik: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Args:
        symbol: The trading symbol (e.g., AAPL, MSFT)
        from_date: Start date in YYYY-MM-DD format (optional)
        to_date: End date in YYYY-MM-DD format (optional)
        min_value: Lower bound on position value (USD).
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
        cik: SEC CIK of the 13F filer (optional). When set, the symbol is not looked up. Company names are not accepted.
    """
    if cik:
        resolved = cik.strip()
    else:
        resolved = await get_cik_for_symbol(symbol)
        if not resolved:
            resolved = await get_cik_for_symbol_alpha_vantage(symbol)
    if not resolved:
        # A failed request, not an empty result: the portfolio endpoint needs a filer CIK (plan 41/22 F5).
        return build_error_envelope(
            code="CIK_REQUIRED",
            failure_stage="validation",
            retryable=False,
            message_safe="No SEC filer CIK was found for this symbol. Pass the filer's CIK as cik.",
        )
    params = {"cik": resolved}
    if from_date:
        params["from"] = from_date
    if to_date:
        params["to"] = to_date

    fetched = await fetch_all_pages(
        path="/v1/institutional/portfolio",
        base_params=params,
    )
    items = apply_filters(
        fetched.rows, min_value=min_value,
        fields_override={"value": ("value", "marketValue", "position")},
    )
    data = replace_list(fetched.raw_first_page, items)
    return format_output(format_institutional_portfolio(data), output_type)


@mcp.tool(**tool_options("get_institutional_ownership"))
@safe_tool
async def get_institutional_ownership(
    symbol: str,
    from_date: str = None,
    to_date: str = None,
    min_value: Optional[float] = None,
    output_type: int = 0,
) -> Dict[str, Any]:
    """
    Args:
        symbol: The trading symbol (e.g., AAPL, MSFT)
        from_date: Start date in YYYY-MM-DD format
        to_date: End date in YYYY-MM-DD format
        min_value: Lower bound on position value (USD).
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    cusip = await get_symbol_cusip(symbol)
    if not cusip:
        return format_error_response(
            f"Could not find CUSIP for symbol {symbol}",
            output_type,
            title="Institutional Ownership",
        )

    params = {"cusip": cusip, "symbol": symbol}
    if from_date:
        params["from"] = from_date
    if to_date:
        params["to"] = to_date

    fetched = await fetch_all_pages(
        path="/v1/institutional/ownership",
        base_params=params,
    )
    items = apply_filters(
        fetched.rows, min_value=min_value,
        fields_override={"value": ("value", "marketValue", "position")},
    )
    data = replace_list(fetched.raw_first_page, items)
    return format_output(format_institutional_ownership(data), output_type)
