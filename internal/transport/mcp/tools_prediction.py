"""Prediction tools for Finance.dev API, primary (authed) server.

This module holds the five `/v1/predictions/*` prediction-market tools (tick
history single and batch, search, one event's contracts, one base event) and
the static US House district lookup. The other primary prediction tools live in
sibling modules: `tools_prediction_reference.py` (categories, election map),
`tools_prediction_streams.py` (live prices, order updates, positions) and
`tools_prediction_orders.py` (account order tools). The upstream routes are
open; `api_request` still sends the usual headers and upstream ignores them.

Registration is unconditional. Visibility is controlled by
`PRIMARY_PREDICTION_TOOLS_ENABLED` (default off): `app/main.py` calls
:func:`apply_primary_prediction_tools_flag` at startup, which hides every tool
in `PRIMARY_PREDICTION_TOOL_NAMES` with a FastMCP visibility transform. A hidden
tool is absent from tools/list and a call to it fails as an unknown tool.
"""

from typing import Any, Dict, List, Optional
from urllib.parse import quote

from fastmcp import FastMCP

from internal.infra.observability import get_logger
from internal.transport.mcp.formatters.prediction import (
    format_prediction_base_event,
    format_prediction_event_contracts,
    format_prediction_historical_data,
    format_prediction_markets_search,
    format_us_house_districts,
    summarize_prediction_ticks,
)
from internal.transport.mcp.output_formats import format_output

from .filter_utils.prediction import (
    HISTORY_INTERVALS,
    apply_contract_filters,
    apply_tick_filters,
    history_results,
    normalize_time_bound,
    strip_venue_passthrough,
    tick_time,
)
from .pagination import mcp_paginate
from .server import mcp
from .tool_description_registry import tool_options
from .tools_common import api_request
from .tools_error_handler import safe_tool
from .us_congressional_districts import all_state_codes, get_state_info

logger = get_logger(__name__)

PREDICTION_MARKET_TOOL_NAMES: frozenset[str] = frozenset({
    "get_prediction_historical_data",
    "get_prediction_historical_data_batch",
    "search_prediction_markets",
    "get_prediction_event_contracts",
    "get_prediction_base_event",
})

PREDICTION_ELECTION_TOOL_NAMES: frozenset[str] = frozenset({
    "get_us_house_districts",
})

PREDICTION_REFERENCE_TOOL_NAMES: frozenset[str] = frozenset({
    "list_prediction_categories",
    "get_prediction_election_map",
})

PREDICTION_STREAM_TOOL_NAMES: frozenset[str] = frozenset({
    "get_prediction_live_prices",
    "get_prediction_order_updates",
    "get_prediction_positions",
})

PREDICTION_ORDER_TOOL_NAMES: frozenset[str] = frozenset({
    "list_prediction_orders",
    "list_prediction_order_history",
    "get_prediction_order",
    "get_prediction_mass_cancel",
    "list_prediction_mass_cancels",
    "place_prediction_order",
    "replace_prediction_order",
    "cancel_prediction_order",
    "mass_cancel_prediction_orders",
})

# Every tool PRIMARY_PREDICTION_TOOLS_ENABLED gates on the primary server.
PRIMARY_PREDICTION_TOOL_NAMES: frozenset[str] = (
    PREDICTION_MARKET_TOOL_NAMES
    | PREDICTION_ELECTION_TOOL_NAMES
    | PREDICTION_REFERENCE_TOOL_NAMES
    | PREDICTION_STREAM_TOOL_NAMES
    | PREDICTION_ORDER_TOOL_NAMES
)

# Upstream batch endpoint caps at 5 symbols per call.
_MAX_BATCH_SYMBOLS = 5

# Upstream tick cap when `limit` is 0 or omitted. Within the window it keeps
# the OLDEST ticks, so on a busy contract one response stops short of now.
_UPSTREAM_TICK_CAP = 10_000
# Pages walked per symbol (the first included) to finish a capped window.
_MAX_TICK_PAGES = 5

_SEARCH_LEVELS = ("contracts", "events", "base-events")
_SEARCH_MAX_PER_PAGE = 100
_SEARCH_MAX_CONTRACTS_PER_HIT = 99


def apply_primary_prediction_tools_flag(server: FastMCP, enabled: bool) -> None:
    """Hide the prediction tools (market and election outlook) on ``server``
    unless ``enabled``.

    A disabled tool is absent from tools/list and a call to it fails as an
    unknown tool.
    """
    if enabled:
        return
    server.disable(names=set(PRIMARY_PREDICTION_TOOL_NAMES))
    logger.info(
        "Prediction tools disabled",
        tools=sorted(PRIMARY_PREDICTION_TOOL_NAMES),
    )


def _output(viz_json: Dict[str, Any], output_type: int) -> Dict[str, Any]:
    """``format_output`` that keeps the payload's root fields.

    The markdown and chart converters render only the table, but these tools
    answer from root fields too: ``summary`` (current odds), ``pagination``
    (the base-event cursor), ``event`` / ``baseEvent`` metadata and
    ``truncated``. Carry them over so every output type has them.
    """
    extras = {k: v for k, v in viz_json.items() if k not in ("table", "chartHints")}
    return {**format_output(viz_json, output_type), **extras}


def _check_interval(interval: Optional[str]) -> None:
    if interval is not None and interval.strip().lower() not in HISTORY_INTERVALS:
        raise ValueError(
            f"interval must be one of {', '.join(HISTORY_INTERVALS)}; got {interval!r}."
        )


def _not_found(kind: str, identifier: str) -> Dict[str, Any]:
    # Without this `@safe_tool` would return an "HTTP 404" with the raw upstream
    # body, which does not say how to recover. Branch on the HTTP status only:
    # the upstream `type` / `code` strings differ from the published docs.
    return {
        "error": "NotFound",
        "message": (
            f"No prediction {kind} {identifier!r}. Use search_prediction_markets "
            f"to find a valid id."
        ),
    }


def _envelope_data(body: Any) -> Dict[str, Any]:
    """The ``data`` object of a ``{success, data}`` envelope, or ``{}``."""
    data = body.get("data") if isinstance(body, dict) else None
    return data if isinstance(data, dict) else {}


async def _complete_window(
    result: Dict[str, Any],
    *,
    to_ts: Optional[str],
    limit: Optional[int],
) -> Dict[str, Any]:
    """Fetch the rest of a window the upstream tick cap cut short.

    A full page means the newest ticks, the ones current odds and
    ``summary.latest_*`` need, were never sent. Walk forward from the last
    tick until a page comes back short. An explicit ``limit`` is the caller
    asking for the oldest N ticks, so it is honoured as-is. ``window_complete``
    says whether the ticks reach the end of the window.
    """
    ticks = list(result.get("ticks") or [])
    if limit is not None and limit > 0:
        return {**result, "ticks": ticks, "window_complete": len(ticks) < limit}

    page_size = len(ticks)
    pages = 1
    while page_size >= _UPSTREAM_TICK_CAP:
        if pages >= _MAX_TICK_PAGES:
            return {**result, "ticks": ticks, "window_complete": False}
        last = ticks[-1]
        params: Dict[str, Any] = {
            "symbol": result.get("symbol"),
            "from": last.get("timestamp"),
            "limit": _UPSTREAM_TICK_CAP,
        }
        if to_ts:
            params["to"] = to_ts
        response = await api_request("GET", "/v1/predictions/historical-data", params=params)
        response.raise_for_status()
        fetched = history_results(response.json())
        page = fetched[0]["ticks"] if fetched else []
        page_size = len(page)
        pages += 1

        # `from` is inclusive, so the page opens with ticks already held: drop
        # anything before the last held tick, and each held tick at its instant.
        cutoff = tick_time(last)
        held_at_cutoff = [t for t in ticks if tick_time(t) == cutoff]
        new: List[Dict[str, Any]] = []
        for tick in page:
            at = tick_time(tick)
            if at < cutoff:
                continue
            if at == cutoff and tick in held_at_cutoff:
                held_at_cutoff.remove(tick)
                continue
            new.append(tick)
        if not new and page_size >= _UPSTREAM_TICK_CAP:
            # A full page of ticks already held: no way forward.
            return {**result, "ticks": ticks, "window_complete": False}
        ticks.extend(new)
    return {**result, "ticks": ticks, "window_complete": True}


def _format_history(
    results_in: List[Dict[str, Any]],
    symbols: List[str],
    *,
    single: bool,
    yes_price_min: Optional[float],
    yes_price_max: Optional[float],
    quantity_min: Optional[int],
    interval: Optional[str],
    last_n: Optional[int],
) -> Dict[str, Any]:
    """Summarise each symbol's full window, THEN filter, then format — in the
    order the caller asked for the symbols."""
    by_symbol = {r.get("symbol"): r for r in results_in}
    results = [by_symbol.get(s) or {"symbol": s, "ticks": []} for s in symbols]
    summaries = [summarize_prediction_ticks(r) for r in results]
    bucket = interval.strip().lower() if interval else None
    filtered = [
        {
            **r,
            "ticks": apply_tick_filters(
                r["ticks"],
                yes_price_min=yes_price_min,
                yes_price_max=yes_price_max,
                quantity_min=quantity_min,
                interval=bucket,
                last_n=last_n,
            ),
        }
        for r in results
    ]
    return format_prediction_historical_data(
        filtered,
        summary=summaries[0] if single else summaries,
    )


@mcp.tool(**tool_options("get_prediction_historical_data"))
@safe_tool
async def get_prediction_historical_data(
    symbol: str,
    from_date: Optional[str] = None,
    to_date: Optional[str] = None,
    limit: Optional[int] = None,
    yes_price_min: Optional[float] = None,
    yes_price_max: Optional[float] = None,
    quantity_min: Optional[int] = None,
    interval: Optional[str] = None,
    last_n: Optional[int] = None,
    output_type: int = 0,
) -> Dict[str, Any]:
    """Tick-level Yes/No price history for one prediction-market contract.

    Args:
        symbol: Contract symbol, e.g. "HORC_1126_Republican".
        from_date: Window start (RFC3339, YYYY-MM-DD, or Unix seconds/ms).
        to_date: Window end (same formats; a bare date includes the whole UTC day).
        limit: Return only the OLDEST N ticks. Omit it to get the whole window.
        yes_price_min: Keep ticks with Yes price >= value.
        yes_price_max: Keep ticks with Yes price <= value.
        quantity_min: Keep ticks with quantity >= value.
        interval: raw | hour | day | week; last tick per UTC bucket.
        last_n: Keep the N most recent ticks after the other filters.
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    if not symbol or not symbol.strip():
        raise ValueError("symbol is required.")
    _check_interval(interval)
    from_ts = normalize_time_bound(from_date)
    to_ts = normalize_time_bound(to_date, end_of_day=True)

    params: Dict[str, Any] = {"symbol": symbol.strip()}
    if from_ts:
        params["from"] = from_ts
    if to_ts:
        params["to"] = to_ts
    if limit is not None:
        params["limit"] = limit

    response = await api_request("GET", "/v1/predictions/historical-data", params=params)
    response.raise_for_status()
    results = [
        await _complete_window(r, to_ts=to_ts, limit=limit)
        for r in history_results(response.json())
    ]
    viz_json = _format_history(
        results,
        [symbol.strip()],
        single=True,
        yes_price_min=yes_price_min,
        yes_price_max=yes_price_max,
        quantity_min=quantity_min,
        interval=interval,
        last_n=last_n,
    )
    return _output(viz_json, output_type)


@mcp.tool(**tool_options("get_prediction_historical_data_batch"))
@safe_tool
async def get_prediction_historical_data_batch(
    symbols: str,
    from_date: Optional[str] = None,
    to_date: Optional[str] = None,
    limit: Optional[int] = None,
    yes_price_min: Optional[float] = None,
    yes_price_max: Optional[float] = None,
    quantity_min: Optional[int] = None,
    interval: Optional[str] = None,
    last_n: Optional[int] = None,
    output_type: int = 0,
) -> Dict[str, Any]:
    """Tick-level Yes/No price history for 2-5 prediction-market contracts in one call.

    The same from/to/limit are applied to every symbol in the batch, and the
    in-process filters apply per symbol (``last_n`` is N per symbol).

    Args:
        symbols: Comma-separated contract symbols (at most 5).
        from_date: Window start, applied to every symbol.
        to_date: Window end, applied to every symbol.
        limit: Return only the OLDEST N ticks per symbol. Omit it for whole windows.
        yes_price_min: Keep ticks with Yes price >= value.
        yes_price_max: Keep ticks with Yes price <= value.
        quantity_min: Keep ticks with quantity >= value.
        interval: raw | hour | day | week; last tick per UTC bucket, per symbol.
        last_n: Keep the N most recent ticks per symbol after the other filters.
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    symbol_list = list(dict.fromkeys(s.strip() for s in (symbols or "").split(",") if s.strip()))
    if not symbol_list:
        raise ValueError("At least one symbol is required (comma-separated).")
    if len(symbol_list) > _MAX_BATCH_SYMBOLS:
        raise ValueError(
            f"The batch endpoint accepts at most {_MAX_BATCH_SYMBOLS} symbols per "
            f"call; got {len(symbol_list)}. Split the request into chunks of "
            f"{_MAX_BATCH_SYMBOLS} or fewer symbols."
        )
    _check_interval(interval)
    from_ts = normalize_time_bound(from_date)
    to_ts = normalize_time_bound(to_date, end_of_day=True)

    queries: List[Dict[str, Any]] = []
    for s in symbol_list:
        q: Dict[str, Any] = {"symbol": s}
        if from_ts:
            q["from"] = from_ts
        if to_ts:
            q["to"] = to_ts
        if limit is not None:
            q["limit"] = limit
        queries.append(q)

    response = await api_request(
        "POST",
        "/v1/predictions/historical-data/batch",
        json={"queries": queries},
    )
    response.raise_for_status()
    # A capped symbol is finished with single-symbol GETs from its last tick.
    results = [
        await _complete_window(r, to_ts=to_ts, limit=limit)
        for r in history_results(response.json())
    ]
    viz_json = _format_history(
        results,
        symbol_list,
        single=False,
        yes_price_min=yes_price_min,
        yes_price_max=yes_price_max,
        quantity_min=quantity_min,
        interval=interval,
        last_n=last_n,
    )
    return _output(viz_json, output_type)


@mcp.tool(**tool_options("search_prediction_markets"))
@safe_tool
async def search_prediction_markets(
    q: Optional[str] = None,
    level: Optional[str] = None,
    state: Optional[str] = None,
    base_event_id: Optional[str] = None,
    event_id: Optional[str] = None,
    tradable: Optional[bool] = None,
    page: Optional[int] = None,
    limit: Optional[int] = None,
    contracts_per_hit: Optional[int] = None,
    output_type: int = 0,
) -> Dict[str, Any]:
    """Search prediction markets at the contract, event, or base-event level.

    Paginated upstream, so every filter is sent upstream and none runs in
    process. Upstream names the page size `perPage`; it ignores `limit`.

    Args:
        q: Free text or symbol prefix. Pass it whenever the user names a market.
        level: contracts (default) | events | base-events.
        state: Upstream state filter (default ACTIVE; "*" for all).
        base_event_id: Only hits under this base event.
        event_id: Only hits under this event.
        tradable: Only tradable (true) or non-tradable (false) hits.
        page: 1-based page number.
        limit: Page size (default 20, max 100).
        contracts_per_hit: Sample contracts per events/base-events hit (default 3, max 99).
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    params: Dict[str, Any] = {}
    if q and q.strip():
        params["q"] = q.strip()
    if level:
        search_level = level.strip().lower()
        if search_level not in _SEARCH_LEVELS:
            raise ValueError(
                f"level must be one of {', '.join(_SEARCH_LEVELS)}; got {level!r}."
            )
        params["type"] = search_level
    if state:
        params["state"] = state
    if base_event_id:
        params["baseEventId"] = base_event_id
    if event_id:
        params["eventId"] = event_id
    if tradable is not None:
        params["tradable"] = tradable
    if page is not None:
        params["page"] = page
    if limit is not None and limit > 0:
        params["perPage"] = min(limit, _SEARCH_MAX_PER_PAGE)
    if contracts_per_hit is not None and contracts_per_hit > 0:
        params["contractsPerHit"] = min(contracts_per_hit, _SEARCH_MAX_CONTRACTS_PER_HIT)

    response = await api_request("GET", "/v1/predictions/search", params=params)
    response.raise_for_status()
    return _output(format_prediction_markets_search(response.json()), output_type)


@mcp.tool(**tool_options("get_prediction_event_contracts"))
@safe_tool
async def get_prediction_event_contracts(
    event_id: str,
    state: Optional[str] = None,
    tradable: Optional[bool] = None,
    strike: Optional[str] = None,
    strike_min: Optional[float] = None,
    strike_max: Optional[float] = None,
    open_only: Optional[bool] = None,
    output_type: int = 0,
) -> Dict[str, Any]:
    """One prediction-market event's metadata and every contract in it.

    Args:
        event_id: Event id, e.g. "HORC_1126".
        state: Keep contracts in this state (exact match).
        tradable: Keep tradable (true) or non-tradable (false) contracts.
        strike: Keep contracts with this strike (exact, case-insensitive).
        strike_min: Keep numeric strikes >= value.
        strike_max: Keep numeric strikes <= value.
        open_only: Keep contracts whose last trade date is today (UTC) or later.
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    if not event_id or not event_id.strip():
        raise ValueError("event_id is required.")
    event_key = event_id.strip()
    response = await api_request(
        "GET",
        f"/v1/predictions/events/{quote(event_key, safe='')}/contracts",
    )
    if response.status_code == 404:
        return _not_found("event", event_key)
    response.raise_for_status()

    inner = _envelope_data(response.json())
    contracts = [
        strip_venue_passthrough(c) for c in inner.get("contracts") or [] if isinstance(c, dict)
    ]
    matched = apply_contract_filters(
        contracts,
        state=state,
        tradable=tradable,
        strike=strike,
        strike_min=strike_min,
        strike_max=strike_max,
        open_only=open_only,
    )
    event = inner.get("event")
    viz_json = format_prediction_event_contracts(
        strip_venue_passthrough(event) if isinstance(event, dict) else None,
        matched,
        contracts_total=len(contracts),
    )
    return _output(viz_json, output_type)


@mcp.tool(**tool_options("get_prediction_base_event"))
@safe_tool
async def get_prediction_base_event(
    base_event_id: str,
    open_only: Optional[bool] = None,
    last_trade_date_from: Optional[str] = None,
    last_trade_date_to: Optional[str] = None,
    state: Optional[str] = None,
    tradable: Optional[bool] = None,
    strike_min: Optional[float] = None,
    strike_max: Optional[float] = None,
    limit: Optional[int] = None,
    cursor: Optional[str] = None,
    output_type: int = 0,
) -> Dict[str, Any]:
    """Every event and contract under one prediction-market base event, newest first.

    The tree is flattened to one row per contract, filtered, sorted newest
    `lastTradeDate` first (upstream sends the oldest period first), then
    paginated with an MCP cursor.

    Args:
        base_event_id: Base event id, e.g. "UNR".
        open_only: Keep contracts whose last trade date is today (UTC) or later.
        last_trade_date_from: Keep contracts with last trade date >= value (YYYY-MM-DD).
        last_trade_date_to: Keep contracts with last trade date <= value (YYYY-MM-DD).
        state: Keep contracts in this state (exact match).
        tradable: Keep tradable (true) or non-tradable (false) contracts.
        strike_min: Keep numeric strikes >= value.
        strike_max: Keep numeric strikes <= value.
        limit: Rows per page (default 50, max 500).
        cursor: pagination.next_cursor from the previous response.
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    if not base_event_id or not base_event_id.strip():
        raise ValueError("base_event_id is required.")
    base_key = base_event_id.strip()
    response = await api_request(
        "GET",
        f"/v1/predictions/base-events/{quote(base_key, safe='')}",
    )
    if response.status_code == 404:
        return _not_found("base event", base_key)
    response.raise_for_status()

    inner = _envelope_data(response.json())
    entries = [e for e in inner.get("events") or [] if isinstance(e, dict)]
    flat: List[Dict[str, Any]] = []
    for entry in entries:
        event = entry.get("event")
        event = strip_venue_passthrough(event) if isinstance(event, dict) else {}
        for contract in entry.get("contracts") or []:
            if isinstance(contract, dict):
                flat.append({**strip_venue_passthrough(contract), "_event": event})

    matched = apply_contract_filters(
        flat,
        state=state,
        tradable=tradable,
        strike_min=strike_min,
        strike_max=strike_max,
        open_only=open_only,
        last_trade_date_from=last_trade_date_from,
        last_trade_date_to=last_trade_date_to,
    )
    matched = sorted(matched, key=lambda c: str(c.get("lastTradeDate") or ""), reverse=True)
    page, next_cursor, total = mcp_paginate(matched, cursor=cursor, limit=limit)

    viz_json = format_prediction_base_event(
        inner.get("baseEvent"),
        page,
        events_total=len(entries),
        contracts_total=len(flat),
        contracts_matched=total,
        next_cursor=next_cursor,
    )
    return _output(viz_json, output_type)


# =============================================================================
# US House district lookup (static, no upstream call)
# =============================================================================


@mcp.tool(**tool_options("get_us_house_districts"))
@safe_tool
async def get_us_house_districts(state: str, output_type: int = 0) -> Dict[str, Any]:
    """A state's US House district codes (static, 119th Congress). No upstream call.

    Args:
        state: Two-letter code or full name, e.g. "CA" or "California".
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    info = get_state_info(state)
    if info is None:
        raise ValueError(
            f"Unknown state {state!r}. Use a two-letter code or full name; "
            f"known codes: {', '.join(all_state_codes())}."
        )
    return _output(format_us_house_districts(info), output_type)
