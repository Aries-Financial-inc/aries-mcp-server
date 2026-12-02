"""Filter helpers for the prediction-market tools in ``tools_prediction.py``.

Every upstream payload these helpers filter is complete in memory — a
symbol's tick history, one event's contracts, a base event's whole tree — so
the filters are exact. ``search_prediction_markets`` is paginated upstream and
deliberately gets none: filtering one page would silently drop matches that
live on the others.

Two upstream behaviours shape the helpers (probed on staging, 2026-09-28):

* Ticks come back oldest-first and the upstream ``limit`` keeps the OLDEST
  ticks, so "current odds" can only come from the tail — hence ``last_n``.
* ``state=ACTIVE`` / ``tradable=true`` persist on contracts that expired in
  2022, so neither says whether a contract is still open — hence
  ``open_only``, which reads ``lastTradeDate`` instead.
"""

from datetime import date, datetime, timezone
from typing import Any, Dict, List, Optional

from ..filters import filter_by_date_range, filter_by_numeric_range, filter_by_status

__all__ = [
    "HISTORY_INTERVALS",
    "apply_contract_filters",
    "apply_tick_filters",
    "history_results",
    "normalize_time_bound",
    "strip_venue_passthrough",
    "tick_time",
]


HISTORY_INTERVALS = ("raw", "hour", "day", "week")

# Unstable venue passthrough. `rawPayload` alone takes the UNR base event from
# 629 KB to 185 KB, and nothing in it is documented as a contract.
_VENUE_PASSTHROUGH_KEYS = ("rawPayload", "tradingSchedule")

_TIME_BOUND_HINT = "Use RFC3339 (2026-01-31T00:00:00Z), YYYY-MM-DD, or Unix seconds/milliseconds."

_UNPARSEABLE_TIME = datetime.min.replace(tzinfo=timezone.utc)


def tick_time(tick: Dict[str, Any]) -> datetime:
    """A tick's timestamp as an aware datetime; unparseable sorts first.

    Upstream timestamps drop trailing fractional zeros ("...:52Z",
    "...:52.6Z", "...:52.601861Z"), so comparing them as strings misorders
    ticks within the same second ("52Z" sorts after "52.1Z").
    """
    try:
        dt = datetime.fromisoformat(str(tick.get("timestamp") or ""))
    except ValueError:
        return _UNPARSEABLE_TIME
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def normalize_time_bound(value: Optional[str], *, end_of_day: bool = False) -> Optional[str]:
    """Normalise a history window bound to RFC3339 UTC.

    The batch endpoint types ``from``/``to`` as date-time only, so both
    history tools send RFC3339 whatever the caller passed. A bare date is
    anchored to the day's bounds in UTC (``end_of_day`` picks 23:59:59.999999,
    as tick timestamps carry microseconds), so a ``to_date`` of "2026-09-27"
    includes that whole day. Raises ``ValueError`` on anything unparseable.
    """
    if value is None:
        return None
    s = str(value).strip()
    if not s:
        return None

    if s.isdigit():
        ts = int(s)
        if ts > 10**11:  # milliseconds
            dt = datetime.fromtimestamp(ts / 1000, tz=timezone.utc)
        else:
            dt = datetime.fromtimestamp(ts, tz=timezone.utc)
        return dt.isoformat().replace("+00:00", "Z")

    if len(s) == 10:
        try:
            day = date.fromisoformat(s)
        except ValueError:
            raise ValueError(f"Invalid date {value!r}. {_TIME_BOUND_HINT}") from None
        return f"{day.isoformat()}T{'23:59:59.999999' if end_of_day else '00:00:00'}Z"

    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        raise ValueError(f"Invalid timestamp {value!r}. {_TIME_BOUND_HINT}") from None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def history_results(data: Any) -> List[Dict[str, Any]]:
    """Per-symbol result dicts from either history endpoint.

    Single (GET) is ``{success, data: {symbol, from, to, count, ticks}}``;
    batch (POST) is ``{success, data: {results: [<same shape>, ...]}}``.
    Ticks are sorted by timestamp so "latest" is always the last element.
    """
    inner = data.get("data") if isinstance(data, dict) else None
    if not isinstance(inner, dict):
        inner = data
    if not isinstance(inner, dict):
        return []
    raw = inner.get("results")
    if not isinstance(raw, list):
        raw = [inner] if ("ticks" in inner or "symbol" in inner) else []

    out: List[Dict[str, Any]] = []
    for result in raw:
        if not isinstance(result, dict):
            continue
        ticks = result.get("ticks")
        ticks = [t for t in ticks if isinstance(t, dict)] if isinstance(ticks, list) else []
        ticks.sort(key=tick_time)
        out.append({**result, "ticks": ticks})
    return out


def _bucket_key(timestamp: Any, interval: str) -> Optional[str]:
    s = str(timestamp or "")
    if len(s) < 13:
        return None
    if interval == "hour":
        return s[:13]
    if interval == "day":
        return s[:10]
    try:
        iso_year, iso_week, _ = date.fromisoformat(s[:10]).isocalendar()
    except ValueError:
        return None
    return f"{iso_year}-W{iso_week:02d}"


def _last_tick_per_bucket(ticks: List[Dict[str, Any]], interval: str) -> List[Dict[str, Any]]:
    """Keep the last tick in each UTC bucket — a close series for charting.
    ``ticks`` must be oldest-first, which :func:`history_results` guarantees."""
    buckets: Dict[str, Dict[str, Any]] = {}
    for tick in ticks:
        key = _bucket_key(tick.get("timestamp"), interval)
        if key is not None:
            buckets[key] = tick
    return list(buckets.values())


def apply_tick_filters(
    ticks: List[Dict[str, Any]],
    *,
    yes_price_min: Optional[float] = None,
    yes_price_max: Optional[float] = None,
    quantity_min: Optional[int] = None,
    interval: Optional[str] = None,
    last_n: Optional[int] = None,
) -> List[Dict[str, Any]]:
    """Price/size bands, then bucketing, then the N most recent ticks."""
    out = filter_by_numeric_range(ticks, ("yesPrice",), yes_price_min, yes_price_max)
    out = filter_by_numeric_range(out, ("quantity",), quantity_min, None)
    if interval and interval != "raw":
        out = _last_tick_per_bucket(out, interval)
    if last_n is not None and last_n > 0:
        out = out[-last_n:]
    return out


def strip_venue_passthrough(obj: Dict[str, Any]) -> Dict[str, Any]:
    """Copy of ``obj`` without the venue passthrough keys."""
    return {k: v for k, v in obj.items() if k not in _VENUE_PASSTHROUGH_KEYS}


def apply_contract_filters(
    contracts: List[Dict[str, Any]],
    *,
    state: Optional[str] = None,
    tradable: Optional[bool] = None,
    strike: Optional[str] = None,
    strike_min: Optional[float] = None,
    strike_max: Optional[float] = None,
    open_only: Optional[bool] = None,
    last_trade_date_from: Optional[str] = None,
    last_trade_date_to: Optional[str] = None,
    today: Optional[date] = None,
) -> List[Dict[str, Any]]:
    """Filter contract rows (event contracts, or a base event's flattened tree).

    A numeric strike bound drops non-numeric strikes ("Republican"), because
    they have no position on the range. ``open_only`` keeps contracts whose
    ``lastTradeDate`` is today (UTC) or later.
    """
    out = filter_by_status(contracts, state, fields=("state",))
    if tradable is not None:
        out = [c for c in out if c.get("tradable") is tradable]
    if strike and strike.strip():
        wanted = strike.strip().lower()
        out = [c for c in out if str(c.get("strikeValue") or "").strip().lower() == wanted]
    out = filter_by_numeric_range(out, ("strikeValue",), strike_min, strike_max)
    if open_only:
        cutoff = (today or datetime.now(timezone.utc).date()).isoformat()
        out = filter_by_date_range(out, ("lastTradeDate",), date_from=cutoff)
    return filter_by_date_range(out, ("lastTradeDate",), last_trade_date_from, last_trade_date_to)
