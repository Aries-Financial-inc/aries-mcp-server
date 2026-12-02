"""Options Tools for Finance.dev API.

This module contains options-related tools including expiry dates, contracts,
open/close prices, trades, quotes, and activity data.
"""

import asyncio
from datetime import date, datetime
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlparse, parse_qs

from internal.infra.observability import get_logger
from internal.infra.mongo.client import get_mongo_pool
from internal.infra.mongo import pagination_cache
from internal.transport.mcp.formatters.options import (
    _as_unified_snapshot_item,
    format_options_chain,
    format_options_expiry_dates,
    format_options_contracts,
    format_options_open_close,
    format_options_previous_day,
    format_options_activity,
    format_options_trades,
    format_options_last_trade,
    format_options_quotes,
    format_options_unusual_activity,
    format_options_snapshot_chain,
    format_volatility_surface,
    format_iv_smile,
)
from internal.transport.mcp.output_formats import format_output
from internal.transport.mcp.formatters.chart_hints import DataCategory, with_chart_hints
from internal.transport.mcp.formatters._format_helpers import US_EASTERN
from .filters import apply_filters
from .filter_utils import extract_list, replace_list
from .filter_utils.options import apply_chain_filters
from .symbols import strike_from_occ_symbol
from .tools_common import api_request, get_credentials_from_context
from .server import mcp
from .tool_description_registry import tool_options
from .tools_error_handler import safe_tool
from ._vol_helpers import fetch_spot_and_expiries, merge_call_put_iv, clean_iv_row, extract_iv_from_contracts, IV_FLOOR

logger = get_logger(__name__)


def _extract_next_cursor(data: Dict[str, Any]) -> Optional[str]:
    """Extract the 'next' pagination cursor from the API response.

    The API returns 'nextUrl' (a full URL with ?next=<cursor>&...) but
    our tool accepts just the cursor token. Extract it from the URL.
    """
    next_url = data.get("nextUrl")
    if not next_url:
        return None
    parsed = parse_qs(urlparse(next_url).query)
    tokens = parsed.get("next", [])
    return tokens[0] if tokens else None


# Plan 41/27 C27-06 (owner decision D27-1): a chain call returns the strikes within this band
# of spot, for one expiry, nearest the money first. A filter can widen the band.
CHAIN_BAND = 0.15
CHAIN_MAX_ROWS = 250  # hard ceiling; the default page is 100 (limit)


def _unlisted_expiry_error(symbol: str, expiry_date: str, listed: List[str]) -> Dict[str, Any]:
    below = [e for e in listed if e < expiry_date][-1:]
    above = [e for e in listed if e > expiry_date][:1]
    nearest = ", ".join(below + above) or "none"
    return {
        "error": "UnlistedExpiry",
        "message": f"Not a listed {symbol} expiry: {expiry_date} (nearest listed: {nearest})",
    }


async def _chain_band_path(
    symbol: str,
    expiry_date: Optional[str],
    contract_type: Optional[str],
    limit: Optional[int],
    min_strike: Optional[float],
    max_strike: Optional[float],
    min_volume: Optional[int],
    table_title: Optional[str],
) -> Dict[str, Any]:
    """One expiry, strikes within the band of spot.

    The default expiry is the earliest listed one with DTE >= 0.
    """
    spot, expiries, err = await fetch_spot_and_expiries(symbol)
    if err:
        return err
    listed = sorted(expiries)
    if expiry_date:
        if expiry_date not in listed:
            return _unlisted_expiry_error(symbol, expiry_date, listed)
        chosen = expiry_date
    else:
        today = _today_et()
        chosen = next(
            (e for e in listed if (d := _dte(e, today)) is not None and d >= 0), None,
        )
        if chosen is None:
            table = {
                "type": "table",
                "title": table_title or f"Options Chain - {symbol}",
                "data": {"headers": ["Message"], "rows": [["No listed expiry on or after today."]]},
            }
            return with_chart_hints(table, DataCategory.KEY_VALUE)

    lo, hi = round(spot * (1 - CHAIN_BAND), 2), round(spot * (1 + CHAIN_BAND), 2)
    # A filter widens the band so that both of its edges fall inside it.
    if min_strike is not None:
        lo, hi = min(lo, min_strike), max(hi, min_strike)
    if max_strike is not None:
        lo, hi = min(lo, max_strike), max(hi, max_strike)
    rows = await _fetch_expiry_contracts(symbol, chosen, lo, hi, propagate_errors=True)
    data = apply_chain_filters(
        {"results": [_as_unified_snapshot_item(r) for r in rows]},
        min_strike=min_strike, max_strike=max_strike,
        min_volume=min_volume, contract_type=contract_type,
    )
    results = sorted(
        data["results"],
        key=lambda r: abs(float((r.get("details") or {}).get("strikePrice") or spot) - spot),
    )
    cap = min(limit or 100, CHAIN_MAX_ROWS)
    band = f"±{CHAIN_BAND:.0%} of {spot:.2f} spot"
    title = table_title or f"Options Chain - {symbol} (exp {chosen}, {band})"
    out = format_options_chain({"results": results[:cap]}, symbol, table_title=title)
    if len(results) > cap:
        note = (f"showing {cap} of {len(results)} nearest the money; "
                "narrow with min_strike, max_strike or contract_type")
        out["table"]["title"] += f"; {note}"
        out["truncated"] = True
        out["completeness"] = {"shown": cap, "total": len(results), "note": note}
    return out


@mcp.tool(**tool_options("get_options_chain"))
@safe_tool
async def get_options_chain(

    symbol: str,
    expiry_date: Optional[str] = None,
    contract_type: Optional[str] = None,
    limit: Optional[int] = None,
    next: Optional[str] = None,
    min_strike: Optional[float] = None,
    max_strike: Optional[float] = None,
    min_volume: Optional[int] = None,
    output_type: int = 0,
) -> Dict[str, Any]:
    """
    Args:
        symbol: Underlying stock symbol (e.g., AAPL, TSLA, MSFT)
        expiry_date: Specific expiry date in YYYY-MM-DD format (optional). When provided, fetches contracts for that expiry only. Use get_options_expiry_dates first to find available dates.
        contract_type: Filter by contract type - 'call' for calls only, 'put' for puts only, omit for both (optional)
        limit: Maximum number of results per page (optional, default: 100, max: 250)
        next: Pagination token for next page of results (optional)
        min_strike: Lower bound on contract strike (USD).
        max_strike: Upper bound on contract strike (USD).
        min_volume: Lower bound on contract volume.
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    # Client-side filters need headroom: fetch a full page upstream, otherwise
    # the filter only ever sees the first `limit` rows (lowest strikes) and
    # near-ATM bands come back empty. Every match in the fetched window is
    # returned — slicing matches to `limit` here would silently lose rows,
    # because the upstream `next` cursor sits past the whole fetched window,
    # so a follow-up page can never revisit the sliced-off matches.
    has_client_filters = (
        min_strike is not None or max_strike is not None
        or min_volume is not None or bool(contract_type)
    )

    def _apply_chain_filters(d: Dict[str, Any]) -> Dict[str, Any]:
        return apply_chain_filters(
            d,
            min_strike=min_strike,
            max_strike=max_strike,
            min_volume=min_volume,
            contract_type=contract_type,
        )

    def _in_strike_band(contract: Dict[str, Any]) -> bool:
        strike = strike_from_occ_symbol(str(contract.get("symbol", "")))
        if strike is None:
            return True
        if min_strike is not None and strike < min_strike:
            return False
        if max_strike is not None and strike > max_strike:
            return False
        return True

    fetch_limit = 250 if has_client_filters else (min(limit, 250) if limit else 100)
    symbol = symbol.strip().upper()

    if not next:
        return format_output(
            await _chain_band_path(
                symbol, expiry_date, contract_type, limit,
                min_strike, max_strike, min_volume, None,
            ),
            output_type,
        )

    # --- Path A: Specific expiry date → fetch contracts, build tickerFrom/tickerTo range ---
    if expiry_date and not next:
        contracts_resp = await api_request(
            "GET", f"/v1/options/{symbol}/contracts/{expiry_date}"
        )
        contracts_resp.raise_for_status()
        contracts_data = contracts_resp.json()

        calls = contracts_data.get("calls", [])
        puts = contracts_data.get("puts", [])

        # Narrow the fetched ticker range to the requested strike band so the
        # snapshot page starts at the caller's strikes, not the chain's lowest.
        if min_strike is not None or max_strike is not None:
            calls = [c for c in calls if _in_strike_band(c)]
            puts = [p for p in puts if _in_strike_band(p)]

        # Determine range boundaries based on contract_type filter
        if contract_type == "call":
            first_list, last_list = calls, calls
        elif contract_type == "put":
            first_list, last_list = puts, puts
        else:
            # Both: calls sort before puts in OCC ordering (C < P)
            first_list = calls or puts
            last_list = puts or calls

        if not first_list or not last_list:
            return format_output(format_options_chain({"results": []}, symbol), output_type)

        # Build O:-prefixed tickerFrom/tickerTo for this single expiry
        first_sym = first_list[0]["symbol"]
        last_sym = last_list[-1]["symbol"]
        ticker_from = f"O:{first_sym}" if not first_sym.startswith("O:") else first_sym
        ticker_to = f"O:{last_sym}" if not last_sym.startswith("O:") else last_sym

        params: Dict[str, Any] = {
            "type": "options",
            "tickerFrom": ticker_from,
            "tickerTo": ticker_to,
            "limit": fetch_limit,
        }

        response = await api_request("GET", "/v1/stocks/unified-snapshot", params=params)
        response.raise_for_status()
        data = response.json()
        data = _apply_chain_filters(data)
        return format_output(format_options_chain(data, symbol, next_page=_extract_next_cursor(data)), output_type)

    # --- Path B: No expiry date → range-based auto-discovery ---
    params: Dict[str, Any] = {
        "type": "options",
    }

    # When paginating with next token, skip contract discovery (cursor encodes position)
    if next:
        params["next"] = next
    else:
        # Step 1: Get all expiry dates for this symbol
        expiry_resp = await api_request("GET", f"/v1/options/{symbol}/expiry-dates")
        expiry_resp.raise_for_status()
        expiry_dates = expiry_resp.json().get("expiryDates", [])
        if not expiry_dates:
            return format_output(format_options_chain({"results": []}, symbol), output_type)

        # Step 2: Get contracts for first AND last expiry (parallel)
        first_resp, last_resp = await asyncio.gather(
            api_request("GET", f"/v1/options/{symbol}/contracts/{expiry_dates[0]}"),
            api_request("GET", f"/v1/options/{symbol}/contracts/{expiry_dates[-1]}"),
        )
        first_resp.raise_for_status()
        last_resp.raise_for_status()

        first_data = first_resp.json()
        last_data = last_resp.json()

        # Step 3: Build ticker range from OCC contract symbols
        # Calls (C) sort before Puts (P), earlier expiry before later
        first_contracts = first_data.get("calls", []) or first_data.get("puts", [])
        last_contracts = last_data.get("puts", []) or last_data.get("calls", [])
        if not first_contracts or not last_contracts:
            return format_output(format_options_chain({"results": []}, symbol), output_type)

        params["tickerFrom"] = f"O:{first_contracts[0]['symbol']}"
        params["tickerTo"] = f"O:{last_contracts[-1]['symbol']}"

    params["limit"] = fetch_limit

    response = await api_request("GET", "/v1/stocks/unified-snapshot", params=params)
    response.raise_for_status()
    data = response.json()
    data = _apply_chain_filters(data)
    return format_output(format_options_chain(data, symbol, next_page=_extract_next_cursor(data)), output_type)


@mcp.tool(**tool_options("get_options_expiry_dates"))
@safe_tool
async def get_options_expiry_dates(symbol: str, output_type: int = 0) -> Dict[str, Any]:
    """
    Args:
        symbol: The trading symbol (e.g., AAPL, MSFT)
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    response = await api_request("GET", f"/v1/options/{symbol}/expiry-dates")
    response.raise_for_status()
    data = response.json()
    return format_output(format_options_expiry_dates(data), output_type)


@mcp.tool(**tool_options("get_options_contracts"))
@safe_tool
async def get_options_contracts(
    symbol: str,
    date: str,
    contract_type: Optional[str] = None,
    min_strike: Optional[float] = None,
    max_strike: Optional[float] = None,
    output_type: int = 0,
) -> Dict[str, Any]:
    """
    Args:
        symbol: The trading symbol (e.g., AAPL, MSFT)
        date: Expiry date in YYYY-MM-DD format (e.g., 2025-01-17)
        contract_type: 'call' or 'put' (optional).
        min_strike: Lower bound on strike (USD).
        max_strike: Upper bound on strike (USD).
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    response = await api_request("GET", f"/v1/options/{symbol}/contracts/{date}")
    response.raise_for_status()
    data = response.json()
    if isinstance(data, dict):
        ct = (contract_type or "").strip().lower()
        for key in ("calls", "puts"):
            if (ct == "call" and key == "puts") or (ct == "put" and key == "calls"):
                data = {**data, key: []}
                continue
            rows = data.get(key) or []
            if isinstance(rows, list):
                rows = apply_filters(
                    rows,
                    min_strike=min_strike,
                    max_strike=max_strike,
                    fields_override={"strike": ("strike", "strikePrice")},
                )
                data = {**data, key: rows}
    return format_output(format_options_contracts(data), output_type)


@mcp.tool(**tool_options("get_options_open_close"))
@safe_tool
async def get_options_open_close(ticker: str, date: str, output_type: int = 0) -> Dict[str, Any]:
    """
    Args:
        ticker: Options ticker in format O:SYMBOLDATE[C|P]STRIKE (e.g., O:AAPL250117C00150000)
        date: Date in YYYY-MM-DD format (e.g., 2025-01-10)
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    params = {"ticker": ticker, "date": date}
    response = await api_request("GET", "/v1/options/open-close", params=params)
    response.raise_for_status()
    data = response.json()
    return format_output(format_options_open_close(data, requested_date=date), output_type)


@mcp.tool(**tool_options("get_options_previous_day"))
@safe_tool
async def get_options_previous_day(ticker: str, output_type: int = 0) -> Dict[str, Any]:
    """
    Args:
        ticker: Options ticker in format O:SYMBOLDATE[C|P]STRIKE (e.g., O:AAPL250117C00150000)
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    params = {"ticker": ticker}
    response = await api_request("GET", "/v1/options/previous-day", params=params)
    response.raise_for_status()
    data = response.json()
    return format_output(format_options_previous_day(data), output_type)


@mcp.tool(**tool_options("get_options_activity"))
@safe_tool
async def get_options_activity(
    symbols: Optional[str] = None,
    contract_type: Optional[str] = None,
    min_value: Optional[float] = None,
    output_type: int = 0,
) -> Dict[str, Any]:
    """
    Args:
        symbols: CSV of underlying tickers to keep.
        contract_type: 'call' or 'put'.
        min_value: Lower bound on trade notional value (USD).
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    response = await api_request("GET", "/v1/options/activity")
    response.raise_for_status()
    data = response.json()
    items = extract_list(data)
    items = apply_filters(
        items,
        symbols=symbols,
        contract_type=contract_type,
        min_value=min_value,
        fields_override={
            "value": ("totalCost", "value", "costBasis", "notional"),
            "contract_type": ("putCall", "type", "contractType"),
        },
    )
    data = replace_list(data, items)
    return format_output(format_options_activity(data), output_type)


@mcp.tool(**tool_options("get_options_trades"))
@safe_tool
async def get_options_trades(
    ticker: str,
    timestamp: Optional[str] = None,
    timestamp_from: Optional[str] = None,
    timestamp_after: Optional[str] = None,
    timestamp_to: Optional[str] = None,
    timestamp_before: Optional[str] = None,
    order: Optional[str] = None,
    limit: Optional[int] = None,
    sort: Optional[str] = None,
    next: Optional[str] = None,
    side: Optional[str] = None,
    min_value: Optional[float] = None,
    output_type: int = 0
) -> Dict[str, Any]:
    """
    Args:
        ticker: Options ticker in format O:SYMBOLDATE[C|P]STRIKE (e.g., O:AAPL250117C00150000)
        timestamp: Specific timestamp in YYYY-MM-DD format (e.g., 2025-01-10) (optional)
        timestamp_from: Start timestamp in YYYY-MM-DD format (e.g., 2025-01-01) (optional)
        timestamp_after: Timestamp after in YYYY-MM-DD format (e.g., 2025-01-01) (optional)
        timestamp_to: End timestamp in YYYY-MM-DD format (e.g., 2025-01-10) (optional)
        timestamp_before: Timestamp before in YYYY-MM-DD format (e.g., 2025-01-10) (optional)
        order: Sort order - 'asc' or 'desc' (optional, default: desc)
        limit: Maximum number of results to return (optional, default: 1000)
        sort: Field to sort by (optional, default: timestamp)
        next: Pagination token for next page (optional)
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    params = {"ticker": ticker}
    if timestamp:
        params["timestamp"] = timestamp
    if timestamp_from:
        params["timestampFrom"] = timestamp_from
    if timestamp_after:
        params["timestampAfter"] = timestamp_after
    if timestamp_to:
        params["timestampTo"] = timestamp_to
    if timestamp_before:
        params["timestampBefore"] = timestamp_before
    if order:
        params["order"] = order
    if limit:
        params["limit"] = limit
    if sort:
        params["sort"] = sort
    if next:
        params["next"] = next
    
    response = await api_request("GET", "/v1/options/trades", params=params)
    response.raise_for_status()
    data = response.json()
    items = extract_list(data)
    items = apply_filters(
        items,
        side=side,
        min_value=min_value,
        fields_override={"side": ("side", "tradeSide"), "value": ("totalCost", "value", "amount")},
    )
    data = replace_list(data, items)
    return format_output(format_options_trades(data), output_type)


@mcp.tool(**tool_options("get_options_last_trade"))
@safe_tool
async def get_options_last_trade(ticker: str, output_type: int = 0) -> Dict[str, Any]:
    """
    Args:
        ticker: Options ticker in format O:SYMBOLDATE[C|P]STRIKE (e.g., O:AAPL250117C00150000)
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    params = {"ticker": ticker}
    response = await api_request("GET", "/v1/options/last-trade", params=params)
    response.raise_for_status()
    data = response.json()
    return format_output(format_options_last_trade(data), output_type)


@mcp.tool(**tool_options("get_options_quotes"))
@safe_tool
async def get_options_quotes(
    ticker: str,
    timestamp: Optional[str] = None,
    timestamp_from: Optional[str] = None,
    timestamp_after: Optional[str] = None,
    timestamp_to: Optional[str] = None,
    timestamp_before: Optional[str] = None,
    order: Optional[str] = None,
    limit: Optional[int] = None,
    sort: Optional[str] = None,
    next: Optional[str] = None,
    output_type: int = 0
) -> Dict[str, Any]:
    """
    Args:
        ticker: Options ticker in format O:SYMBOLDATE[C|P]STRIKE (e.g., O:AAPL250117C00150000)
        timestamp: Specific timestamp in YYYY-MM-DD format (e.g., 2025-01-10) (optional)
        timestamp_from: Start timestamp in YYYY-MM-DD format (e.g., 2025-01-01) (optional)
        timestamp_after: Timestamp after in YYYY-MM-DD format (e.g., 2025-01-01) (optional)
        timestamp_to: End timestamp in YYYY-MM-DD format (e.g., 2025-01-10) (optional)
        timestamp_before: Timestamp before in YYYY-MM-DD format (e.g., 2025-01-10) (optional)
        order: Sort order - 'asc' or 'desc' (optional, default: desc)
        limit: Maximum number of results to return (optional, default: 1000)
        sort: Field to sort by (optional, default: timestamp)
        next: Pagination token for next page (optional)
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    params = {"ticker": ticker}
    if timestamp:
        params["timestamp"] = timestamp
    if timestamp_from:
        params["timestampFrom"] = timestamp_from
    if timestamp_after:
        params["timestampAfter"] = timestamp_after
    if timestamp_to:
        params["timestampTo"] = timestamp_to
    if timestamp_before:
        params["timestampBefore"] = timestamp_before
    if order:
        params["order"] = order
    if limit:
        params["limit"] = limit
    if sort:
        params["sort"] = sort
    if next:
        params["next"] = next
    
    response = await api_request("GET", "/v1/options/quotes", params=params)
    response.raise_for_status()
    data = response.json()
    return format_output(format_options_quotes(data), output_type)


# get_options_quotes filters: the upstream targets a single OCC contract via
# `ticker`, so contract_type filtering is implicit in the ticker itself.


@mcp.tool(**tool_options("get_options_unusual_activity"))
@safe_tool
async def get_options_unusual_activity(
    symbol: str,
    page: int = 1,
    page_size: int = 50,
    contract_type: Optional[str] = None,
    sentiment: Optional[str] = None,
    min_value: Optional[float] = None,
) -> Dict[str, Any]:
    """
    Args:
        symbol: The trading symbol (e.g., AAPL, MSFT, TSLA)
        page: Page number to return (default 1)
        page_size: Number of results per page (1-100, default 50)
        contract_type: 'call' or 'put'.
        sentiment: CSV (e.g. "BULLISH,BEARISH,NEUTRAL"); case-insensitive.
        min_value: Lower bound on trade notional value (USD).
    """
    symbol = symbol.strip().upper()
    page = max(1, page)
    page_size = max(1, min(page_size, 100))

    # Build a session-scoped cache key
    _, _, mcp_session_id, user_session_id = await get_credentials_from_context()
    session_id = mcp_session_id or user_session_id or "anonymous"
    cache_key = pagination_cache.make_cache_key(
        session_id, "unusual_options", symbol
    )

    pool = get_mongo_pool()

    # 1. Check cache (with page clamping)
    if pool is not None:
        cached = await pagination_cache.get_page_clamped(
            pool, cache_key, page, page_size
        )
        if cached is not None:
            return format_options_unusual_activity(
                cached["data"],
                symbol,
                page=cached["page"],
                page_size=page_size,
                total=cached["total"],
            )

    # 2. Cache miss — fetch full dataset from API (no pagination server-side)
    response = await api_request(
        "GET", f"/v1/options/unusual_activity/{symbol}"
    )
    response.raise_for_status()
    data = response.json()

    # Normalize to flat list
    if isinstance(data, list):
        all_trades: List[Dict[str, Any]] = data
    elif isinstance(data, dict):
        all_trades = (
            data.get("trades")
            or data.get("activities")
            or data.get("data")
            or data.get("results")
            or []
        )
    else:
        all_trades = []

    total = len(all_trades)

    # 3. Store full dataset in cache
    if pool is not None and all_trades:
        await pagination_cache.put(pool, cache_key, all_trades)

    # 4. Clamp page to valid range, then slice
    page_data, page, total = pagination_cache.clamp_page_slice(
        all_trades, page, page_size
    )

    page_data = apply_filters(
        page_data,
        contract_type=contract_type,
        sentiment=sentiment,
        min_value=min_value,
        fields_override={
            "contract_type": ("putCall", "type", "contractType"),
            "value": ("totalCost", "value", "notional"),
        },
    )

    return format_options_unusual_activity(
        page_data,
        symbol,
        page=page,
        page_size=page_size,
        total=total,
    )


@mcp.tool(**tool_options("get_options_snapshot_chain"))
@safe_tool
async def get_options_snapshot_chain(
    underlying_asset: str,
    strike_price: Optional[float] = None,
    expiration_date: Optional[str] = None,
    contract_type: Optional[str] = None,
    strike_price_gte: Optional[float] = None,
    strike_price_gt: Optional[float] = None,
    strike_price_lte: Optional[float] = None,
    strike_price_lt: Optional[float] = None,
    expiration_date_gte: Optional[str] = None,
    expiration_date_gt: Optional[str] = None,
    expiration_date_lte: Optional[str] = None,
    expiration_date_lt: Optional[str] = None,
    order: Optional[str] = None,
    limit: Optional[int] = None,
    sort: Optional[str] = None,
    output_type: int = 0,
) -> Dict[str, Any]:
    """
    Args:
        underlying_asset: The underlying ticker symbol (e.g., AAPL, MSFT)
        strike_price: Exact strike price to filter by (optional)
        expiration_date: Exact expiration date to filter by in YYYY-MM-DD format (optional)
        contract_type: Filter by contract type - 'call' or 'put' (optional)
        strike_price_gte: Strike price greater than or equal to (optional)
        strike_price_gt: Strike price greater than (optional)
        strike_price_lte: Strike price less than or equal to (optional)
        strike_price_lt: Strike price less than (optional)
        expiration_date_gte: Expiration date greater than or equal to in YYYY-MM-DD format (optional)
        expiration_date_gt: Expiration date greater than in YYYY-MM-DD format (optional)
        expiration_date_lte: Expiration date less than or equal to in YYYY-MM-DD format (optional)
        expiration_date_lt: Expiration date less than in YYYY-MM-DD format (optional)
        order: Sort order - 'asc' or 'desc' (optional)
        limit: Maximum number of results, 1-250 (optional)
        sort: Field to sort by (optional)
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    params = {}
    if strike_price is not None:
        params["strikePrice"] = strike_price
    if expiration_date:
        params["expirationDate"] = expiration_date
    if contract_type:
        params["contractType"] = contract_type
    if strike_price_gte is not None:
        params["strikePriceGte"] = strike_price_gte
    if strike_price_gt is not None:
        params["strikePriceGt"] = strike_price_gt
    if strike_price_lte is not None:
        params["strikePriceLte"] = strike_price_lte
    if strike_price_lt is not None:
        params["strikePriceLt"] = strike_price_lt
    if expiration_date_gte:
        params["expirationDateGte"] = expiration_date_gte
    if expiration_date_gt:
        params["expirationDateGt"] = expiration_date_gt
    if expiration_date_lte:
        params["expirationDateLte"] = expiration_date_lte
    if expiration_date_lt:
        params["expirationDateLt"] = expiration_date_lt
    if order:
        params["order"] = order
    if limit is not None:
        params["limit"] = limit
    if sort:
        params["sort"] = sort

    response = await api_request(
        "GET",
        f"/v1/options/snapshot/chain/{underlying_asset}",
        params=params if params else None,
    )
    response.raise_for_status()
    data = response.json()
    return format_output(format_options_snapshot_chain(data, underlying_asset), output_type)


# ---------------------------------------------------------------------------
# Volatility surface  (single tool replaces 8-10 LLM tool calls)
# ---------------------------------------------------------------------------

async def _fetch_expiry_contracts(
    symbol: str,
    expiry_date: str,
    low_strike: float,
    high_strike: float,
    propagate_errors: bool = False,
) -> List[Dict[str, Any]]:
    """Fetch contracts for a single expiry with strike range filters."""
    params: Dict[str, Any] = {
        "expirationDate": expiry_date,
        "strikePriceGte": low_strike,
        "strikePriceLte": high_strike,
        "limit": 250,
        "order": "asc",
        "sort": "ticker",
    }
    try:
        resp = await api_request("GET", f"/v1/options/snapshot/chain/{symbol}", params=params)
        resp.raise_for_status()
        data = resp.json()
        results = data.get("results", [])

        # Paginate if needed (rare with strike filters)
        while data.get("nextUrl"):
            cursor = _extract_next_cursor(data)
            if not cursor:
                break
            resp = await api_request(
                "GET",
                f"/v1/options/snapshot/chain/{symbol}",
                params={"next": cursor, "limit": 250},
            )
            resp.raise_for_status()
            data = resp.json()
            results.extend(data.get("results", []))

        return results
    except Exception as exc:
        if propagate_errors:
            raise
        logger.warning(f"Failed to fetch {symbol} expiry {expiry_date}: {exc}")
        return []


# Default DTE ladder: a mix of near-term (3-30 days) and far-term (60-545
# days) expirations so the surface always has shape. num_expiries takes the
# first N, so the default 7 reaches ~120 DTE; LEAPS need max_dte.
_DTE_TARGETS = [3, 7, 14, 30, 60, 90, 120, 180, 270, 365, 545]
_MAX_EXPIRIES = 12


def _today_et() -> date:
    """Today's date in New York; DTE counts calendar days from it.

    DTE used to count from naive server time, which truncated the part of
    today already gone (an expiry two days out read 1 DTE) and, on a UTC
    host, moved to tomorrow at midnight UTC (20:00 ET in summer).
    """
    return datetime.now(US_EASTERN).date()


def _dte(expiry: str, today: date) -> Optional[int]:
    """Calendar days from *today* to a YYYY-MM-DD expiry; None if unparseable."""
    try:
        return (datetime.strptime(expiry, "%Y-%m-%d").date() - today).days
    except ValueError:
        return None


def _geometric_dte_targets(num_expiries: int, horizon: int) -> List[int]:
    """*num_expiries* DTE targets spaced geometrically from 3 to *horizon*,
    rounded to whole days (a short horizon can round two onto one day)."""
    low = _DTE_TARGETS[0]
    ratio = (max(horizon, low) / low) ** (1 / (num_expiries - 1))
    return list(dict.fromkeys(round(low * ratio ** i) for i in range(num_expiries)))


def _requested_expiries(
    symbol: str,
    expiries: str,
    listed: List[str],
) -> Tuple[List[str], Optional[Dict[str, Any]]]:
    """Parse the comma-separated ``expiries`` arg against *listed* (sorted).

    Returns (sorted dates, None), or ([], error) when a date is malformed,
    there is only one or more than _MAX_EXPIRIES, or one is not listed; the unlisted
    error names the listed dates on either side of each unlisted one.
    """
    requested: List[str] = []
    for raw in expiries.split(","):
        raw = raw.strip()
        if not raw:
            continue
        try:
            exp = datetime.strptime(raw, "%Y-%m-%d").date().isoformat()
        except ValueError:
            return [], {
                "error": "InvalidExpiry",
                "message": f"expiries must be YYYY-MM-DD dates; got {raw!r}",
            }
        if exp not in requested:
            requested.append(exp)

    if len(requested) > _MAX_EXPIRIES:
        return [], {
            "error": "TooManyExpiries",
            "message": f"expiries takes at most {_MAX_EXPIRIES} dates; got {len(requested)}",
        }
    if len(requested) == 1:
        return [], {
            "error": "TooFewExpiries",
            "message": (
                f"A surface needs at least 2 expiries; got only {requested[0]}. "
                "Use get_iv_smile for a single expiry."
            ),
        }

    unlisted = []
    for exp in requested:
        if exp in listed:
            continue
        nearest = [e for e in listed if e < exp][-1:] + [e for e in listed if e > exp][:1]
        unlisted.append(f"{exp} (nearest listed: {', '.join(nearest) or 'none'})")
    if unlisted:
        return [], {
            "error": "UnlistedExpiry",
            "message": f"Not a listed {symbol} expiry: {'; '.join(unlisted)}",
        }

    return sorted(requested), None


def _select_spread_expiries(
    all_expiries: List[str],
    targets: List[int],
    today: date,
) -> List[str]:
    """Pick the listed expiry nearest each DTE target (each expiry once)."""
    dte_map: Dict[str, int] = {}
    for exp in all_expiries:
        dte = _dte(exp, today)
        # Skip 0-1 DTE — too few strikes have IV, creates extreme canyon
        if dte is not None and dte >= 2:
            dte_map[exp] = dte

    if not dte_map:
        return sorted(all_expiries[:len(targets)])

    selected: List[str] = []
    used: set = set()
    for target in targets:
        best = min(dte_map, key=lambda e: abs(dte_map[e] - target))
        if best not in used:
            selected.append(best)
            used.add(best)

    return sorted(selected)




def _remove_row_outliers(
    row: List[Optional[float]],
    threshold: float = 2.5,
) -> List[Optional[float]]:
    """Replace statistical outliers in a row with None."""
    values = [v for v in row if v is not None]
    if len(values) < 4:
        return row

    mean = sum(values) / len(values)
    variance = sum((v - mean) ** 2 for v in values) / len(values)
    std = variance ** 0.5
    if std == 0:
        return row

    return [
        v if (v is None or abs(v - mean) <= threshold * std) else None
        for v in row
    ]


def _interpolate_row(row: List[Optional[float]]) -> List[Optional[float]]:
    """Fill interior None gaps with linear interpolation.

    Leading/trailing Nones are left as-is (Plotly handles them natively).
    """
    n = len(row)
    out = list(row)

    i = 0
    while i < n:
        if out[i] is not None:
            i += 1
            continue

        left = i - 1
        j = i
        while j < n and out[j] is None:
            j += 1
        right = j

        if left >= 0 and right < n and out[left] is not None and out[right] is not None:
            span = right - left
            for k in range(left + 1, right):
                frac = (k - left) / span
                out[k] = round(out[left] + frac * (out[right] - out[left]), 2)

        i = right

    return out


@mcp.tool(**tool_options("get_volatility_surface"))
@safe_tool
async def get_volatility_surface(
    symbol: str,
    num_expiries: Optional[int] = None,
    max_dte: Optional[int] = None,
    expiries: Optional[str] = None,
    strike: Optional[float] = None,
    output_type: int = 0,
) -> Dict[str, Any]:
    """Build and return a pre-rendered 3D implied volatility surface.

    Fetches ALL contracts in one bulk call, filters to ATM zone,
    picks DTE-spread expiries, and returns a clean surface for Plotly.

    Args:
        symbol: Underlying stock symbol (e.g., AAPL, TSLA, MSFT)
        num_expiries: Max expiry dates to include (default 7, max 12; the
            default DTE ladder has 11 targets)
        max_dte: Furthest DTE to reach, e.g. for LEAPS (optional). The
            num_expiries targets then run geometrically from 3 to
            min(max_dte, furthest listed DTE).
        expiries: Comma-separated listed expiry dates, YYYY-MM-DD, at most 12
            (optional). Used instead of num_expiries and max_dte.
        strike: Strike price (optional). Adds summary.term_structure_at_strike:
            the IV per expiry at the listed strike nearest it.
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    symbol = symbol.strip().upper()
    num_expiries = max(2, min(num_expiries or 7, _MAX_EXPIRIES))
    if max_dte is not None and max_dte < _DTE_TARGETS[0]:
        return {
            "error": "InvalidMaxDte",
            "message": f"max_dte must be at least {_DTE_TARGETS[0]}; got {max_dte}",
        }

    today = _today_et()

    MONEYNESS = 0.30     # ±30% of spot price
    MAX_STRIKES = 50     # Downsample if more than this

    # --- Phase 1: Fetch spot price + expiry dates in parallel (fast) ---
    spot_price, all_expiries, err = await fetch_spot_and_expiries(symbol)
    if err:
        return err

    if len(all_expiries) < 2:
        return {"error": "InsufficientExpiries", "message": f"Only {len(all_expiries)} expiry dates for {symbol}; need at least 2"}

    # --- Phase 2: Select target expiries + fetch per-expiry in parallel ---
    available = sorted(all_expiries)
    furthest_dte = _dte(available[-1], today)
    requested: Optional[List[str]] = None
    targets: Optional[List[int]] = None
    if expiries:
        requested, err = _requested_expiries(symbol, expiries, available)
        if err:
            return err
    if requested:
        selected_dates = requested
        num_expiries = len(requested)
        rule = "the requested expiries (num_expiries and max_dte not applied)"
    else:
        if max_dte is not None:
            horizon = max_dte if furthest_dte is None else min(max_dte, furthest_dte)
            targets = _geometric_dte_targets(num_expiries, horizon)
            rule = (
                "the listed expiry nearest each DTE target, targets spaced geometrically "
                "from 3 to min(max_dte, furthest listed DTE); expiries under 2 DTE skipped"
            )
        else:
            targets = _DTE_TARGETS[:num_expiries]
            rule = (
                "the listed expiry nearest each of the first num_expiries fixed DTE "
                "targets; expiries under 2 DTE skipped"
            )
        # Never claim more expiries than there are targets to pick them.
        num_expiries = len(targets)
        selected_dates = _select_spread_expiries(all_expiries, targets, today)

    low_bound = round(spot_price * (1.0 - MONEYNESS), 2)
    high_bound = round(spot_price * (1.0 + MONEYNESS), 2)

    # Parallel fetch — one call per expiry with strike filters (~50-100 contracts each)
    expiry_results = await asyncio.gather(*[
        _fetch_expiry_contracts(symbol, exp, low_bound, high_bound)
        for exp in selected_dates
    ])

    # --- Phase 3: Extract {strike: iv} per expiry ---
    expiry_all: Dict[str, Dict[float, float]] = {}
    expiry_calls: Dict[str, Dict[float, float]] = {}
    expiry_puts: Dict[str, Dict[float, float]] = {}
    total_contracts = 0
    total_with_iv = 0

    for exp_date, contracts in zip(selected_dates, expiry_results):
        call_iv, put_iv, tc, twi = extract_iv_from_contracts(contracts)
        total_contracts += tc
        total_with_iv += twi

        all_strikes_for_exp = sorted(set(call_iv.keys()) | set(put_iv.keys()))
        all_iv = dict(zip(all_strikes_for_exp, merge_call_put_iv(call_iv, put_iv, all_strikes_for_exp)))
        # Remove None entries from all_iv (merge_call_put_iv returns None for missing)
        all_iv = {k: v for k, v in all_iv.items() if v is not None}

        if all_iv:
            expiry_all[exp_date] = all_iv
        if call_iv:
            expiry_calls[exp_date] = call_iv
        if put_iv:
            expiry_puts[exp_date] = put_iv

    if not expiry_all:
        return {"error": "NoIVData", "message": f"No implied volatility data found for {symbol}."}

    selected_dates_valid = sorted(expiry_all.keys())

    # --- Phase 4: Build z-matrices (all / calls / puts) ---
    all_strikes: set = set()
    for exp in selected_dates_valid:
        all_strikes.update(expiry_all[exp].keys())
    strikes = sorted(all_strikes)

    if not strikes:
        return {"error": "NoStrikesInRange", "message": f"No strikes found near spot ${spot_price:.2f} for {symbol}"}

    dte_values: List[int] = []
    expiry_labels: List[str] = []
    z_all: List[List[Optional[float]]] = []
    z_calls: List[List[Optional[float]]] = []
    z_puts: List[List[Optional[float]]] = []

    for exp_date in selected_dates_valid:
        dte_values.append(max(_dte(exp_date, today) or 0, 0))
        expiry_labels.append(exp_date)
        z_all.append([expiry_all[exp_date].get(s) for s in strikes])
        z_calls.append([expiry_calls.get(exp_date, {}).get(s) for s in strikes])
        z_puts.append([expiry_puts.get(exp_date, {}).get(s) for s in strikes])

    # Read before Phase 5: the requested strike's column may not survive the
    # coverage drop or the downsample.
    term_structure_strike: Optional[float] = None
    term_structure_at_strike: Optional[List[Dict[str, Any]]] = None
    if strike is not None:
        term_structure_strike = min(strikes, key=lambda s: abs(s - strike))
        term_structure_at_strike = [
            {
                "expiry": exp_date,
                "dte": dte,
                "iv": expiry_all[exp_date].get(term_structure_strike),
                "iv_call": expiry_calls.get(exp_date, {}).get(term_structure_strike),
                "iv_put": expiry_puts.get(exp_date, {}).get(term_structure_strike),
            }
            for exp_date, dte in zip(selected_dates_valid, dte_values)
        ]

    # --- Phase 5: Clean the surface ---

    # 5a. Drop strike columns with <50% expiry coverage (based on "all" matrix)
    num_rows = len(z_all)
    min_coverage = max(1, num_rows // 2)
    keep_cols = [
        j for j in range(len(strikes))
        if sum(1 for row in z_all if row[j] is not None) >= min_coverage
    ]
    dropped_strike_columns: List[float] = []
    if keep_cols:
        kept = set(keep_cols)
        dropped_strike_columns = [s for j, s in enumerate(strikes) if j not in kept]
        strikes = [strikes[j] for j in keep_cols]
        z_all = [[row[j] for j in keep_cols] for row in z_all]
        z_calls = [[row[j] for j in keep_cols] for row in z_calls]
        z_puts = [[row[j] for j in keep_cols] for row in z_puts]

    # 5b. Downsample strikes to MAX_STRIKES
    if len(strikes) > MAX_STRIKES:
        indices = [round(i * (len(strikes) - 1) / (MAX_STRIKES - 1)) for i in range(MAX_STRIKES)]
        indices = list(dict.fromkeys(indices))
        strikes = [strikes[i] for i in indices]
        z_all = [[row[i] for i in indices] for row in z_all]
        z_calls = [[row[i] for i in indices] for row in z_calls]
        z_puts = [[row[i] for i in indices] for row in z_puts]

    # 5c. Drop expiry rows with <30% data coverage. A selected expiry with no
    # IV at all never reached the matrix; it is reported at 0% coverage.
    good_rows = []
    low_rows = []
    for i, row in enumerate(z_all):
        coverage = sum(1 for v in row if v is not None) / len(row) if row else 0
        if coverage >= 0.3:
            good_rows.append(i)
        else:
            low_rows.append((expiry_labels[i], coverage))

    dropped_low_coverage = [
        {"expiry": exp, "coverage_pct": 0.0} for exp in selected_dates if exp not in expiry_all
    ]
    if good_rows:
        dropped_low_coverage += [
            {"expiry": exp, "coverage_pct": round(coverage * 100, 1)} for exp, coverage in low_rows
        ]
        z_all = [z_all[i] for i in good_rows]
        z_calls = [z_calls[i] for i in good_rows]
        z_puts = [z_puts[i] for i in good_rows]
        dte_values = [dte_values[i] for i in good_rows]
        expiry_labels = [expiry_labels[i] for i in good_rows]

    # 5d. Interior-only interpolation
    z_all = [_interpolate_row(row) for row in z_all]
    z_calls = [_interpolate_row(row) for row in z_calls]
    z_puts = [_interpolate_row(row) for row in z_puts]

    expiry_selection = {
        "rule": rule,
        "dte_targets": targets,
        "num_expiries": num_expiries,
        "max_dte": max_dte,
        "requested_expiries": requested,
        "available_expiries": available,
        "furthest_available_expiry": available[-1],
        "furthest_available_dte": furthest_dte,
        "selected_expiries": selected_dates,
        "dropped_low_coverage": sorted(dropped_low_coverage, key=lambda d: d["expiry"]),
        "dropped_strike_columns": dropped_strike_columns,
        "moneyness_band_pct": round(MONEYNESS * 100),
        "as_of_et": today.isoformat(),
    }

    return format_output(
        format_volatility_surface(
        symbol=symbol,
        spot_price=spot_price,
        z_all=z_all,
        z_calls=z_calls,
        z_puts=z_puts,
        strikes=strikes,
        dte_values=dte_values,
        expiry_dates=expiry_labels,
        contracts_with_iv=total_with_iv,
        total_contracts=total_contracts,
        expiry_selection=expiry_selection,
        term_structure_strike=term_structure_strike,
        term_structure_at_strike=term_structure_at_strike,
    ),
        output_type,
    )


# ---------------------------------------------------------------------------
# IV Smile  (single-expiry 2D chart — strike vs IV)
# ---------------------------------------------------------------------------


def _select_near_term_expiry(
    all_expiries: List[str],
    today: date,
    target_dte: int = 30,
) -> Optional[str]:
    """Pick the available expiry closest to *target_dte* days from today."""
    dte_map: Dict[str, int] = {}
    for exp in all_expiries:
        dte = _dte(exp, today)
        if dte is not None and dte >= 2:
            dte_map[exp] = dte
    if not dte_map:
        return None
    return min(dte_map, key=lambda e: abs(dte_map[e] - target_dte))


@mcp.tool(**tool_options("get_iv_smile"))
@safe_tool
async def get_iv_smile(
    symbol: str,
    expiry_date: Optional[str] = None,
    contract_type: Optional[str] = None,
    strike_range_pct: Optional[float] = None,
    output_type: int = 0,
) -> Dict[str, Any]:
    """Build and return a pre-rendered 2D IV smile chart for a single expiry.

    Handles all data fetching internally: spot price, expiry selection,
    options IV data. Returns a chart-ready 2D line chart and a concise
    summary for the LLM to analyse.

    Args:
        symbol: Underlying stock symbol (e.g., AAPL, TSLA, MSFT)
        expiry_date: Specific expiry in YYYY-MM-DD. If omitted or not listed,
            picks ~30 DTE (a substitution is named in the summary).
        contract_type: 'call', 'put', or omit for both (default).
        strike_range_pct: Strike filter as fraction of spot price.
            0.3 means 70%-130% of spot. (default 0.3)
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    symbol = symbol.strip().upper()
    strike_range_pct = strike_range_pct if strike_range_pct is not None else 0.30

    today = _today_et()

    # --- Phase 1: Fetch spot price + expiry dates in parallel ---
    spot_price, all_expiries, err = await fetch_spot_and_expiries(symbol)
    if err:
        return err

    if not all_expiries:
        return {"error": "NoExpiries", "message": f"No expiry dates available for {symbol}"}

    # Select expiry
    expiry_note: Optional[str] = None
    if expiry_date and expiry_date in all_expiries:
        selected_expiry = expiry_date
    else:
        selected_expiry = _select_near_term_expiry(all_expiries, today)
        if selected_expiry is None:
            return {"error": "NoExpiries", "message": f"No valid future expiry dates for {symbol}"}
        if expiry_date:
            expiry_note = (
                f"{expiry_date} is not a listed {symbol} expiry; showing {selected_expiry}, "
                f"the listed expiry nearest 30 DTE, instead."
            )

    # Compute DTE
    dte = max(_dte(selected_expiry, today) or 0, 0)

    # Compute strike bounds
    low_bound = round(spot_price * (1.0 - strike_range_pct), 2)
    high_bound = round(spot_price * (1.0 + strike_range_pct), 2)

    # --- Phase 2: Fetch contracts and extract IV ---
    contracts = await _fetch_expiry_contracts(symbol, selected_expiry, low_bound, high_bound)
    call_iv, put_iv, total_contracts, total_with_iv = extract_iv_from_contracts(contracts)

    # Filter by requested contract_type
    req_ct = None
    if contract_type is not None:
        req_ct = contract_type.strip().lower()
        if req_ct not in ("call", "put"):
            req_ct = None

    if req_ct == "call":
        all_strike_keys = sorted(call_iv.keys())
    elif req_ct == "put":
        all_strike_keys = sorted(put_iv.keys())
    else:
        all_strike_keys = sorted(set(call_iv.keys()) | set(put_iv.keys()))

    if not all_strike_keys:
        return {
            "error": "NoIVData",
            "message": f"No implied volatility data found for {symbol} at {selected_expiry}. "
                       f"This may happen for low-liquidity symbols or outside market hours.",
        }

    strikes = list(all_strike_keys)

    # Build IV arrays
    if req_ct == "call":
        call_ivs = [call_iv.get(s) for s in strikes]
        put_ivs = None
        combined_ivs = call_ivs
    elif req_ct == "put":
        call_ivs = None
        put_ivs = [put_iv.get(s) for s in strikes]
        combined_ivs = put_ivs
    else:
        call_ivs = [call_iv.get(s) for s in strikes]
        put_ivs = [put_iv.get(s) for s in strikes]
        combined_ivs = merge_call_put_iv(call_iv, put_iv, strikes)

    # --- Phase 3: Clean data ---
    combined_ivs = clean_iv_row(combined_ivs, _remove_row_outliers, _interpolate_row)
    if call_ivs is not None:
        call_ivs = clean_iv_row(call_ivs, _remove_row_outliers, _interpolate_row)
    if put_ivs is not None:
        put_ivs = clean_iv_row(put_ivs, _remove_row_outliers, _interpolate_row)

    return format_output(
        format_iv_smile(
        symbol=symbol,
        spot_price=spot_price,
        strikes=strikes,
        call_ivs=call_ivs,
        put_ivs=put_ivs,
        combined_ivs=combined_ivs,
        expiry_date=selected_expiry,
        dte=dte,
        contracts_with_iv=total_with_iv,
        total_contracts=total_contracts,
        requested_expiry_date=expiry_date if expiry_note else None,
        expiry_note=expiry_note,
    ),
        output_type,
    )
