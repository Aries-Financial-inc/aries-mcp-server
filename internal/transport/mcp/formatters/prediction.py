"""Viz-JSON formatters for the prediction-market tools (/v1/predictions/*)
and the election-outlook tools (/v1/prediction/house|senate|governor).

Tick history is a multi-series TIME_SERIES table (one Symbol column, so Yes
prices of several contracts chart as separate lines). Search hits, event
contracts, base-event rows and election outlooks are lookup tables with no
chart compatibility, so they use the KEY_VALUE data category.

Each formatter also puts the fields the model answers from at the payload
root (``summary``, ``pagination``, ``event``, ``baseEvent``, ``truncated``),
next to ``table`` and ``chartHints``.
"""

from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Any, Dict, List, Optional, Tuple

from internal.transport.mcp.filter_utils.prediction import tick_time
from internal.transport.mcp.formatters._format_helpers import _fmt_date
from internal.transport.mcp.formatters.chart_hints import (
    DataCategory,
    with_chart_hints,
)

# Upstream echoes an unbounded window's start as the zero time.
_ZERO_TIME_PREFIX = "0001-01-01"

# Row cap on the tick table. Upstream serves up to 10,000 ticks per symbol and
# the batch tool takes 5 symbols; the newest rows are the ones every question
# ("what are the odds now", "how did they move lately") needs.
MAX_HISTORY_ROWS = 500

_MONTH_ABBR = ["", "Jan", "Feb", "Mar", "Apr", "May", "Jun",
               "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]

_INCOMPLETE_WINDOW_NOTE = (
    "The upstream tick cap stopped this window short of its end, so latest_* is "
    "the last tick fetched, NOT the current price. Pass a later from_date."
)

_VENUE_TIME_NOTE = (
    "expected*Time values are venue-local clock times. The source marks them "
    "with a trailing 'Z' that is only a label, not UTC: do not convert them."
)


def _empty_table(title: str, message: str) -> Dict[str, Any]:
    table = {
        "type": "table",
        "title": title,
        "data": {"headers": ["Message"], "rows": [[message]]},
    }
    return with_chart_hints(table, DataCategory.KEY_VALUE)


def _num(v: Any) -> str:
    """Render a numeric field. Empty string for None, else str()."""
    return "" if v is None else str(v)


def _decimal(v: Any) -> Optional[Decimal]:
    if v is None or v == "":
        return None
    try:
        return Decimal(str(v))
    except InvalidOperation:
        return None


def _tradable_label(v: Any) -> str:
    if v is True:
        return "Yes"
    if v is False:
        return "No"
    return "" if v is None else str(v)


def _fmt_period(time_specifier: Any) -> str:
    """'2026.11' -> 'Nov 2026'. Anything else is returned as-is."""
    s = "" if time_specifier is None else str(time_specifier)
    year, _, month = s.partition(".")
    if year.isdigit() and month.isdigit() and 1 <= int(month) <= 12:
        return f"{_MONTH_ABBR[int(month)]} {year}"
    return s


def _venue_time(v: Any) -> str:
    """Venue-local clock time, rendered without the misleading 'Z'."""
    if not v:
        return ""
    return str(v).replace("T", " ").rstrip("Z")


def _fmt_tick_time(tick: Dict[str, Any]) -> str:
    """A tick's timestamp, keeping the fractional second (trailing zeros
    trimmed, as upstream sends it) so trades within one second stay distinct."""
    at = tick_time(tick)
    if not at.microsecond:
        return _fmt_date(tick.get("timestamp"), with_time=True)
    return at.strftime("%b %d, %Y %H:%M:%S") + f".{at.microsecond:06d}".rstrip("0")


def _unwrap(data: Any) -> Dict[str, Any]:
    if isinstance(data, dict):
        inner = data.get("data") if isinstance(data.get("data"), dict) else data
        return inner if isinstance(inner, dict) else {}
    return {}


def summarize_prediction_ticks(result: Dict[str, Any]) -> Dict[str, Any]:
    """Headline numbers over one symbol's FULL fetched window.

    Computed before the in-process filters, so ``latest_*`` is always the true
    latest tick: a ``yes_price_max`` band or ``last_n`` must never turn an old
    tick into "current odds". Prices stay decimal strings, as upstream sends
    them. ``result`` comes from ``filter_utils.prediction.history_results``,
    which sorts ticks oldest-first.
    """
    ticks = result.get("ticks") or []
    summary: Dict[str, Any] = {
        "symbol": result.get("symbol", ""),
        "ticks_in_window": len(ticks),
    }
    if result.get("window_complete") is False:
        summary["window_complete"] = False
        summary["window_note"] = _INCOMPLETE_WINDOW_NOTE
    elif "window_complete" in result:
        summary["window_complete"] = True
    window_from = result.get("from")
    if window_from and not str(window_from).startswith(_ZERO_TIME_PREFIX):
        summary["window_from"] = window_from
    if result.get("to"):
        summary["window_to"] = result["to"]
    if not ticks:
        return summary

    first, latest = ticks[0], ticks[-1]
    summary.update({
        "latest_yes": latest.get("yesPrice"),
        "latest_no": latest.get("noPrice"),
        "latest_at": latest.get("timestamp"),
        "first_yes": first.get("yesPrice"),
    })
    first_yes, latest_yes = _decimal(first.get("yesPrice")), _decimal(latest.get("yesPrice"))
    if first_yes is not None and latest_yes is not None:
        summary["change_yes"] = f"{latest_yes - first_yes:+}"
    yes = [d for d in (_decimal(t.get("yesPrice")) for t in ticks) if d is not None]
    if yes:
        summary["high_yes"] = str(max(yes))
        summary["low_yes"] = str(min(yes))
    summary["total_quantity"] = sum(
        q for q in (t.get("quantity") for t in ticks) if isinstance(q, (int, float))
    )
    return summary


def format_prediction_historical_data(
    results: List[Dict[str, Any]],
    summary: Any = None,
) -> Dict[str, Any]:
    """Format prediction-market tick history as one multi-series time-series table.

    ``results`` are per-symbol dicts whose ``ticks`` are already filtered;
    ``summary`` (from :func:`summarize_prediction_ticks`, one dict for the
    single-symbol tool, a list for batch) is attached at the payload root.

    At most :data:`MAX_HISTORY_ROWS` rows are kept, newest first across all
    symbols — one shared cutoff time, so a multi-series chart still compares
    the same window — and the payload says so via ``truncated``.
    """
    entries: List[Tuple[datetime, List[str]]] = []
    for result in results:
        symbol = result.get("symbol", "")
        for tick in result.get("ticks") or []:
            entries.append((
                tick_time(tick),
                [
                    symbol,
                    _fmt_tick_time(tick),
                    _num(tick.get("yesPrice")),
                    _num(tick.get("noPrice")),
                    _num(tick.get("quantity")),
                ],
            ))

    total = len(entries)
    truncated = total > MAX_HISTORY_ROWS
    if truncated:
        keep = set(sorted(range(total), key=lambda i: entries[i][0])[-MAX_HISTORY_ROWS:])
        entries = [e for i, e in enumerate(entries) if i in keep]
    rows = [row for _, row in entries]

    if not rows:
        payload = _empty_table("Prediction Market History", "No historical ticks found")
    else:
        per_symbol: Dict[str, int] = {}
        for row in rows:
            per_symbol[row[0]] = per_symbol.get(row[0], 0) + 1
        counts = ", ".join(f"{s}: {n}" for s, n in per_symbol.items())
        table = {
            "type": "table",
            "title": f"Prediction Market History ({counts} ticks)",
            "data": {
                "headers": ["Symbol", "Timestamp", "Yes Price", "No Price", "Quantity"],
                "rows": rows,
            },
        }
        payload = with_chart_hints(
            table,
            DataCategory.TIME_SERIES,
            recommended="line",
            series_field="Symbol",
        )

    if summary is not None:
        payload["summary"] = summary
    if truncated:
        payload["truncated"] = True
        payload["truncationNote"] = (
            f"Showing the newest {MAX_HISTORY_ROWS} of {total} ticks. Pass "
            f"interval=\"day\" (or \"hour\"/\"week\") or last_n for a shorter "
            f"series; summary still covers the full window."
        )
    return payload


def _top_contracts(hit: Dict[str, Any]) -> str:
    contracts = hit.get("contracts")
    if not isinstance(contracts, list):
        return ""
    return ", ".join(
        c["symbol"] for c in contracts if isinstance(c, dict) and c.get("symbol")
    )


def _truncate(text: Any, limit: int) -> str:
    s = "" if text is None else str(text)
    return s if len(s) <= limit else s[: limit - 1].rstrip() + "…"


def format_prediction_markets_search(data: Any) -> Dict[str, Any]:
    """Format /v1/predictions/search as viz-json table.

    Unwraps ``{success, data: {type, hits, found, page, perPage}}``. The table
    shape follows ``data.type``: contract hits, event hits, or base-event hits
    (the last two carry ``contractsFound`` and a few sample ``contracts``).
    """
    inner = _unwrap(data)
    level = inner.get("type") or "contracts"
    hits = [h for h in inner.get("hits") or [] if isinstance(h, dict)]

    if level == "events":
        headers = [
            "Event ID", "Base Event ID", "Event", "Question", "Period",
            "Contracts Found", "Top Contracts",
        ]
        rows = [[
            h.get("eventId", ""),
            h.get("baseEventId", ""),
            h.get("eventDisplayName", ""),
            h.get("eventQuestion", ""),
            _fmt_period(h.get("timeSpecifier")),
            _num(h.get("contractsFound")),
            _top_contracts(h),
        ] for h in hits]
    elif level == "base-events":
        headers = ["Base Event ID", "Underlying", "Contracts Found", "Top Contracts"]
        rows = [[
            h.get("baseEventId", ""),
            _truncate(h.get("underlyingSpec"), 120),
            _num(h.get("contractsFound")),
            _top_contracts(h),
        ] for h in hits]
    else:
        headers = [
            "Symbol", "Event ID", "Base Event ID", "Question", "Strike",
            "Last Trade Date", "Expiration Date", "State", "Tradable",
        ]
        rows = [[
            h.get("symbol", ""),
            h.get("eventId", ""),
            h.get("baseEventId", ""),
            h.get("question", ""),
            _num(h.get("strikeValue")),
            _fmt_date(h.get("lastTradeDate")),
            _fmt_date(h.get("expirationDate")),
            h.get("state", ""),
            _tradable_label(h.get("tradable")),
        ] for h in hits]

    found = inner.get("found")
    page = inner.get("page")
    pagination = {
        "found": found,
        "page": page,
        "per_page": inner.get("perPage"),
        "shown": len(rows),
    }

    if not rows:
        payload = _empty_table("Prediction Market Search", "No prediction markets found")
        payload["pagination"] = pagination
        return payload

    title_parts: List[str] = [f"{len(rows)} shown"]
    if isinstance(found, int):
        title_parts.append(f"{found} total")
    if isinstance(page, int):
        title_parts.append(f"page {page}")
    table = {
        "type": "table",
        "title": f"Prediction Market Search: {level} ({', '.join(title_parts)})",
        "data": {"headers": headers, "rows": rows},
    }
    payload = with_chart_hints(table, DataCategory.KEY_VALUE)
    payload["pagination"] = pagination
    return payload


def _event_header(event: Dict[str, Any]) -> Dict[str, Any]:
    """Event metadata for the payload root. Venue times keep their clock value
    but lose the 'Z'; see :data:`_VENUE_TIME_NOTE`."""
    header: Dict[str, Any] = {
        "eventId": event.get("eventId", ""),
        "baseEventId": event.get("baseEventId", ""),
        "eventDisplayName": event.get("eventDisplayName", ""),
        "eventQuestion": event.get("eventQuestion", ""),
        "period": _fmt_period(event.get("timeSpecifier")),
        "sourceAgency": event.get("sourceAgency", ""),
        "sourceAgencyUrl": event.get("sourceAgencyUrl", ""),
        "underlyingSpec": event.get("underlyingSpec", ""),
    }
    venue_times = {
        key: _venue_time(event.get(key))
        for key in ("expectedLastTradeTime", "expectedResolutionTime", "expectedPayoutTime")
        if event.get(key)
    }
    if venue_times:
        header.update(venue_times)
        header["timesNote"] = _VENUE_TIME_NOTE
    header["lastSyncedAt"] = event.get("lastSyncedAt", "")
    return header


def format_prediction_event_contracts(
    event: Optional[Dict[str, Any]],
    contracts: List[Dict[str, Any]],
    contracts_total: int,
) -> Dict[str, Any]:
    """Format /v1/predictions/events/{eventId}/contracts as viz-json table.

    ``contracts`` are already filtered; ``contracts_total`` is the event's
    unfiltered count. Event metadata goes in the ``event`` field.
    """
    event_meta: Dict[str, Any] = event if isinstance(event, dict) else {}
    event_id = event_meta.get("eventId", "")
    display_name = event_meta.get("eventDisplayName", "")

    rows: List[List[str]] = []
    for c in contracts:
        price_limit = c.get("priceLimit")
        if not isinstance(price_limit, dict):
            price_limit = {}
        rows.append([
            c.get("symbol", ""),
            _num(c.get("strikeValue")),
            c.get("strikeUnit", ""),
            c.get("evaluationType", ""),
            c.get("question", ""),
            c.get("state", ""),
            _tradable_label(c.get("tradable")),
            _num(c.get("tickSize")),
            _num(c.get("minTradeQty")),
            _num(price_limit.get("low")),
            _num(price_limit.get("high")),
            _fmt_date(c.get("startDate")),
            _fmt_date(c.get("lastTradeDate")),
            _fmt_date(c.get("expirationDate")),
        ])

    if rows:
        table = {
            "type": "table",
            "title": (
                f"Contracts for {event_id}"
                + (f": {display_name}" if display_name else "")
                + f" ({len(rows)} of {contracts_total})"
            ),
            "data": {
                "headers": [
                    "Symbol", "Strike", "Strike Unit", "Condition", "Question",
                    "State", "Tradable", "Tick Size", "Min Qty", "Price Low",
                    "Price High", "Start Date", "Last Trade Date", "Expiration Date",
                ],
                "rows": rows,
            },
        }
        payload = with_chart_hints(table, DataCategory.KEY_VALUE)
    else:
        message = (
            "No contracts match the filters for this event"
            if contracts_total
            else "No contracts found for this event"
        )
        payload = _empty_table("Event Contracts", message)

    payload["event"] = _event_header(event_meta)
    payload["contracts_total"] = contracts_total
    payload["contracts_matched"] = len(rows)
    return payload


def format_prediction_base_event(
    base_event: Optional[Dict[str, Any]],
    rows_in: List[Dict[str, Any]],
    *,
    events_total: int,
    contracts_total: int,
    contracts_matched: int,
    next_cursor: Optional[str],
) -> Dict[str, Any]:
    """Format one page of /v1/predictions/base-events/{baseEventId}.

    ``rows_in`` are contract dicts flattened out of the event tree, each
    carrying its parent event under ``_event``, already filtered, sorted and
    paginated. Counts describe the whole base event and the filtered set.
    """
    base_meta: Dict[str, Any] = base_event if isinstance(base_event, dict) else {}
    base_event_id = base_meta.get("baseEventId", "")

    rows: List[List[str]] = []
    for c in rows_in:
        event = c.get("_event")
        if not isinstance(event, dict):
            event = {}
        rows.append([
            c.get("eventId") or event.get("eventId", ""),
            event.get("eventDisplayName", ""),
            _fmt_period(event.get("timeSpecifier")),
            c.get("symbol", ""),
            _num(c.get("strikeValue")),
            c.get("evaluationType", ""),
            _fmt_date(c.get("lastTradeDate")),
            _fmt_date(c.get("expirationDate")),
            c.get("state", ""),
            _tradable_label(c.get("tradable")),
        ])

    if rows:
        table = {
            "type": "table",
            "title": (
                f"Base event {base_event_id}: {len(rows)} of {contracts_matched} "
                f"matching contracts ({contracts_total} total, {events_total} events)"
            ),
            "data": {
                "headers": [
                    "Event ID", "Event", "Period", "Symbol", "Strike", "Condition",
                    "Last Trade Date", "Expiration Date", "State", "Tradable",
                ],
                "rows": rows,
            },
        }
        payload = with_chart_hints(table, DataCategory.KEY_VALUE)
    else:
        message = (
            "No contracts match the filters for this base event"
            if contracts_total
            else "No contracts found for this base event"
        )
        payload = _empty_table("Base Event", message)

    payload["baseEvent"] = {
        "baseEventId": base_event_id,
        "firstSeenAt": base_meta.get("firstSeenAt", ""),
        "lastSyncedAt": base_meta.get("lastSyncedAt", ""),
        "events_total": events_total,
        "contracts_total": contracts_total,
        "contracts_matched": contracts_matched,
    }
    payload["pagination"] = {"next_cursor": next_cursor, "total": contracts_matched}
    return payload


def format_us_house_districts(info: Dict[str, Any]) -> Dict[str, Any]:
    """Format a ``us_congressional_districts.get_state_info`` record as a
    Field/Value table, with the record's own keys at the payload root."""
    table = {
        "type": "table",
        "title": f"US House Districts: {info['state']} ({info['total_districts']})",
        "data": {
            "headers": ["Field", "Value"],
            "rows": [
                ["State", info["state"]],
                ["State Code", info["state_code"]],
                ["Total Districts", str(info["total_districts"])],
                ["Districts", ", ".join(info["districts"])],
            ],
        },
    }
    return {**with_chart_hints(table, DataCategory.KEY_VALUE), **info}
