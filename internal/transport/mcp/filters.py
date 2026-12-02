"""Client-side filter helpers shared across MCP tools.

All filters are pure functions over ``List[Dict[str, Any]]``. They are applied
*after* fetching from the backend — no backend support is required. Every
helper is a no-op when its primary argument is ``None``/empty, so tools can
unconditionally call ``apply_filters`` with whatever kwargs they have.

The ``apply_filters`` dispatcher is the single entry point tool code uses.
"""

from typing import Any, Dict, Iterable, List, Optional

from internal.domain.sector_taxonomy import canonical_label


_Row = Dict[str, Any]


# ---------------------------------------------------------------------------
# Internal lookups
# ---------------------------------------------------------------------------

def _csv_set(value: Optional[str]) -> Optional[set[str]]:
    """Parse a CSV string into a set of upper-cased, stripped tokens. None on empty."""
    if value is None:
        return None
    tokens = {p.strip().upper() for p in str(value).split(",") if p.strip()}
    return tokens or None


def _get_field(row: _Row, candidates: Iterable[str]) -> Any:
    """Return the first non-None value among the candidate keys.

    Supports dotted paths (``"session.close"``) so callers can reach into
    nested objects without flattening the payload first.
    """
    for key in candidates:
        if "." in key:
            cur: Any = row
            for part in key.split("."):
                if not isinstance(cur, dict) or part not in cur:
                    cur = None
                    break
                cur = cur[part]
            if cur is not None:
                return cur
        elif key in row and row[key] is not None:
            return row[key]
    return None


def _as_float(value: Any) -> Optional[float]:
    try:
        if value is None or value == "":
            return None
        return float(value)
    except (TypeError, ValueError):
        return None


# ---------------------------------------------------------------------------
# Enum / token filters
# ---------------------------------------------------------------------------

def filter_by_status(
    rows: List[_Row],
    status: Optional[str],
    fields: Iterable[str] = ("status", "state", "orderStatus"),
) -> List[_Row]:
    wanted = _csv_set(status)
    if not wanted:
        return rows
    return [r for r in rows if str(_get_field(r, fields) or "").upper() in wanted]


def filter_by_side(
    rows: List[_Row],
    side: Optional[str],
    fields: Iterable[str] = ("side", "transactionType", "direction"),
) -> List[_Row]:
    wanted = _csv_set(side)
    if not wanted:
        return rows
    return [r for r in rows if str(_get_field(r, fields) or "").upper() in wanted]


def filter_by_order_type(
    rows: List[_Row],
    order_type: Optional[str],
    fields: Iterable[str] = ("type", "orderType", "order_type"),
) -> List[_Row]:
    wanted = _csv_set(order_type)
    if not wanted:
        return rows
    return [r for r in rows if str(_get_field(r, fields) or "").upper() in wanted]


def filter_by_contract_type(
    rows: List[_Row],
    contract_type: Optional[str],
    fields: Iterable[str] = ("contract_type", "contractType", "type", "putCall"),
) -> List[_Row]:
    if not contract_type:
        return rows
    wanted = contract_type.strip().lower()
    if not wanted:
        return rows
    return [r for r in rows if str(_get_field(r, fields) or "").lower().startswith(wanted)]


def filter_by_sentiment(
    rows: List[_Row],
    sentiment: Optional[str],
    fields: Iterable[str] = ("sentiment",),
) -> List[_Row]:
    wanted = _csv_set(sentiment)
    if not wanted:
        return rows
    return [r for r in rows if str(_get_field(r, fields) or "").upper() in wanted]


def filter_by_sector(
    rows: List[_Row],
    sector: Optional[str],
    fields: Iterable[str] = ("sector", "gsector", "industry"),
) -> List[_Row]:
    if not sector:
        return rows
    wanted = canonical_label(sector)
    return [r for r in rows if canonical_label(_get_field(r, fields)) == wanted]


def filter_by_category(
    rows: List[_Row],
    category: Optional[str],
    fields: Iterable[str] = ("category",),
) -> List[_Row]:
    wanted = _csv_set(category)
    if not wanted:
        return rows
    return [r for r in rows if str(_get_field(r, fields) or "").upper() in wanted]


# ---------------------------------------------------------------------------
# Symbol filters
# ---------------------------------------------------------------------------

_SYMBOL_FIELDS = ("symbol", "ticker", "T", "underlying", "underlyingSymbol")


def filter_by_symbol_contains(
    rows: List[_Row],
    query: Optional[str],
    fields: Iterable[str] = _SYMBOL_FIELDS,
) -> List[_Row]:
    if not query:
        return rows
    q = query.strip().upper()
    if not q:
        return rows
    return [r for r in rows if q in str(_get_field(r, fields) or "").upper()]


def filter_by_symbols(
    rows: List[_Row],
    symbols_csv: Optional[str],
    fields: Iterable[str] = _SYMBOL_FIELDS,
) -> List[_Row]:
    wanted = _csv_set(symbols_csv)
    if not wanted:
        return rows
    return [r for r in rows if str(_get_field(r, fields) or "").upper() in wanted]


# ---------------------------------------------------------------------------
# Numeric range filters
# ---------------------------------------------------------------------------

def filter_by_numeric_range(
    rows: List[_Row],
    fields: Iterable[str],
    min_value: Optional[float] = None,
    max_value: Optional[float] = None,
) -> List[_Row]:
    if min_value is None and max_value is None:
        return rows
    out: List[_Row] = []
    for r in rows:
        raw = _get_field(r, fields)
        v = _as_float(raw)
        if v is None:
            continue
        if min_value is not None and v < min_value:
            continue
        if max_value is not None and v > max_value:
            continue
        out.append(r)
    return out


# ---------------------------------------------------------------------------
# Importance filter (>= threshold)
# ---------------------------------------------------------------------------

def filter_by_importance(
    rows: List[_Row],
    threshold: Optional[int],
    fields: Iterable[str] = ("importance", "impact"),
) -> List[_Row]:
    if threshold is None:
        return rows
    out: List[_Row] = []
    for r in rows:
        v = _as_float(_get_field(r, fields))
        if v is None:
            continue
        if v < threshold:
            continue
        out.append(r)
    return out


# ---------------------------------------------------------------------------
# Date range filter (string compare on YYYY-MM-DD / ISO prefixes)
# ---------------------------------------------------------------------------

def filter_by_date_range(
    rows: List[_Row],
    fields: Iterable[str],
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
) -> List[_Row]:
    """Inclusive date-range filter.

    Compares lexicographically on the first 10 chars (``YYYY-MM-DD``), which
    works for date-only strings and ISO-8601 timestamps alike. Rows whose
    date field is missing/unparseable are dropped only when at least one bound
    is provided.
    """
    if not date_from and not date_to:
        return rows
    lo = (date_from or "")[:10]
    hi = (date_to or "")[:10]
    out: List[_Row] = []
    for r in rows:
        raw = _get_field(r, fields)
        if raw is None:
            continue
        d = str(raw)[:10]
        if lo and d < lo:
            continue
        if hi and d > hi:
            continue
        out.append(r)
    return out


# ---------------------------------------------------------------------------
# Sort
# ---------------------------------------------------------------------------

def apply_sort(
    rows: List[_Row],
    sort_by: Optional[str],
    sort_order: Optional[str] = "desc",
) -> List[_Row]:
    if not sort_by:
        return rows
    reverse = (sort_order or "desc").strip().lower() != "asc"

    # Partition so rows missing the sort key always trail, regardless of
    # direction. Mixing them into a single ``sorted`` call with a tuple key
    # flips placement on reverse=True.
    sortable: List[_Row] = []
    nulls: List[_Row] = []
    for r in rows:
        (sortable if r.get(sort_by) is not None else nulls).append(r)

    try:
        sortable = sorted(sortable, key=lambda r: r.get(sort_by), reverse=reverse)
    except TypeError:
        sortable = sorted(sortable, key=lambda r: str(r.get(sort_by, "")), reverse=reverse)
    return sortable + nulls


# ---------------------------------------------------------------------------
# Dispatcher
# ---------------------------------------------------------------------------

# Map of dispatcher kwarg → (helper, default field-name tuple key)
# Field overrides are passed via the ``fields_override`` argument keyed by
# kwarg name when a tool's payload uses non-standard field names.

def apply_filters(
    rows: List[_Row],
    *,
    # token / enum
    status: Optional[str] = None,
    side: Optional[str] = None,
    order_type: Optional[str] = None,
    contract_type: Optional[str] = None,
    sentiment: Optional[str] = None,
    sector: Optional[str] = None,
    category: Optional[str] = None,
    # symbol
    symbol_contains: Optional[str] = None,
    symbols: Optional[str] = None,
    # importance
    importance: Optional[int] = None,
    # numeric ranges — each is (min, max) pair against a set of fields
    min_price: Optional[float] = None,
    max_price: Optional[float] = None,
    min_volume: Optional[float] = None,
    max_volume: Optional[float] = None,
    min_market_cap: Optional[float] = None,
    max_market_cap: Optional[float] = None,
    min_change_pct: Optional[float] = None,
    max_change_pct: Optional[float] = None,
    min_strike: Optional[float] = None,
    max_strike: Optional[float] = None,
    min_value: Optional[float] = None,
    max_value: Optional[float] = None,
    # date range
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    # sort
    sort_by: Optional[str] = None,
    sort_order: Optional[str] = None,
    # field overrides for tools whose payloads use non-standard keys
    fields_override: Optional[Dict[str, Iterable[str]]] = None,
) -> List[_Row]:
    """Apply any subset of the standard filter vocabulary to ``rows``.

    All arguments are optional; ``None`` means "skip this filter". Per-tool
    code can pass every filter unconditionally — no-ops cost essentially
    nothing. ``fields_override`` lets a tool remap a filter to its payload
    schema, e.g. ``{"min_value": ("notional", "totalCost")}``.

    Returns a *new* list. The input list is not mutated.
    """
    if not isinstance(rows, list):
        return rows  # tolerate non-list payloads — caller's responsibility
    fo = fields_override or {}

    def _fields(name: str, default: Iterable[str]) -> Iterable[str]:
        return fo.get(name, default)

    rows = filter_by_status(rows, status, _fields("status", ("status", "state", "orderStatus")))
    rows = filter_by_side(rows, side, _fields("side", ("side", "transactionType", "direction")))
    rows = filter_by_order_type(rows, order_type, _fields("order_type", ("type", "orderType", "order_type")))
    rows = filter_by_contract_type(rows, contract_type, _fields("contract_type", ("contract_type", "contractType", "type", "putCall")))
    rows = filter_by_sentiment(rows, sentiment, _fields("sentiment", ("sentiment",)))
    rows = filter_by_sector(rows, sector, _fields("sector", ("sector", "gsector", "industry")))
    rows = filter_by_category(rows, category, _fields("category", ("category",)))

    rows = filter_by_symbol_contains(rows, symbol_contains, _fields("symbol_contains", _SYMBOL_FIELDS))
    rows = filter_by_symbols(rows, symbols, _fields("symbols", _SYMBOL_FIELDS))

    rows = filter_by_importance(rows, importance, _fields("importance", ("importance", "impact")))

    rows = filter_by_numeric_range(rows, _fields("price", ("price", "lastPrice", "last")), min_price, max_price)
    rows = filter_by_numeric_range(rows, _fields("volume", ("volume", "v")), min_volume, max_volume)
    rows = filter_by_numeric_range(rows, _fields("market_cap", ("marketCap", "marketCapitalization")), min_market_cap, max_market_cap)
    rows = filter_by_numeric_range(rows, _fields("change_pct", ("changePercent", "changesPercentage", "dp")), min_change_pct, max_change_pct)
    rows = filter_by_numeric_range(rows, _fields("strike", ("strike", "strikePrice")), min_strike, max_strike)
    rows = filter_by_numeric_range(rows, _fields("value", ("value", "notional", "totalCost", "amount")), min_value, max_value)

    rows = filter_by_date_range(rows, _fields("date", ("date", "transactionDate", "filingDate", "publishedDate")), date_from, date_to)

    rows = apply_sort(rows, sort_by, sort_order)

    return rows
