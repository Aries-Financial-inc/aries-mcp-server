"""Viz-JSON formatters for stock screener tools."""

import json
from typing import Any, Dict, List, Optional

from internal.data.screener_tags import get_all_tags, get_stock_exchanges_by_id
from internal.infra.observability import get_logger
from internal.transport.mcp.filters import _as_float
from internal.transport.mcp.formatters.chart_hints import (
    DataCategory,
    with_chart_hints,
)

logger = get_logger(__name__)

# The Percentage tags of the catalog are decimals (0.25 = 25%). A value
# outside [-1, 1] is returned as written and noted; nothing is rescaled.
PCT_DECIMAL_MAX: float = 1.0
PCT_TAGS = frozenset(t["tag"] for t in get_all_tags() if t.get("units") == "Percentage")

# Hard cap on cached screener matches. Keeps the flattened result set safely
# under MongoDB's 16MB document limit; a total at this cap means the true
# match count may be higher.
SCREENER_MAX_CACHE_ROWS: int = 20_000


def _scale_notes(stocks: List[Any]) -> List[str]:
    """One note per Percentage tag with values outside the decimal range."""
    outside: Dict[str, List[str]] = {}
    for stock in stocks:
        if not isinstance(stock, dict):
            continue
        for tag in sorted(PCT_TAGS & stock.keys()):
            value = _as_float(stock.get(tag))
            if value is not None and abs(value) > PCT_DECIMAL_MAX:
                outside.setdefault(tag, []).append(str(stock[tag]))
    return [
        f"Check scale: {tag} is outside the decimal range the screener uses for percentages "
        f"(0.25 = 25%) for {len(values)} row(s), e.g. {values[0]}. Shown as returned; "
        "the scale is not confirmed."
        for tag, values in outside.items()
    ]


def _load_exchange_mic_by_id() -> Dict[str, str]:
    """Load exchange_id -> MIC map once for fast row-level enrichment."""
    payload = get_stock_exchanges_by_id()
    mic_by_id: Dict[str, str] = {}
    for exchange_id, exchange_data in payload.items():
        if not isinstance(exchange_id, str) or not isinstance(exchange_data, dict):
            continue
        mic = exchange_data.get("mic")
        if isinstance(mic, str) and mic:
            mic_by_id[exchange_id] = mic

    return mic_by_id


_EXCHANGE_MIC_BY_ID: Dict[str, str] = _load_exchange_mic_by_id()


def _flatten_intrinio_item(item: Dict[str, Any]) -> Dict[str, Any]:
    """Flatten a nested Intrinio SecurityScreenResult into a flat dict.

    Handles the raw Intrinio shape where each result has a nested ``security``
    object and a ``data`` array of tag/value pairs.  If the item is already
    flat (i.e. the backend wrapper pre-flattened it), it is returned as-is.
    """
    if "security" not in item:
        return item

    flat: Dict[str, Any] = {}
    security = item.get("security", {})
    for k, v in security.items():
        flat[k] = v

    for entry in item.get("data", []):
        tag = entry.get("tag", "")
        text = entry.get("text_value")
        num = entry.get("number_value")
        value = str(text) if text is not None else (str(num) if num is not None else "")
        if tag:
            flat[tag] = value

    return flat


def _transform_stock_row(
    stock: Dict[str, Any],
    exchange_memo: Dict[str, str],
    unique_exchange_ids: set[str],
    stats: Dict[str, int],
) -> Dict[str, Any]:
    """Drop selected ids and replace stock_exchange_id with exchange_mic."""
    transformed: Dict[str, Any] = {}

    for key, value in stock.items():
        if key == "id":
            continue

        if key == "stock_exchange_id":
            exchange_id = str(value) if value is not None else ""
            if exchange_id:
                unique_exchange_ids.add(exchange_id)

            if exchange_id not in exchange_memo:
                mic = _EXCHANGE_MIC_BY_ID.get(exchange_id)
                if mic:
                    exchange_memo[exchange_id] = mic
                    stats["mapped"] += 1
                else:
                    exchange_memo[exchange_id] = exchange_id
                    stats["fallback"] += 1

            transformed["exchange_mic"] = exchange_memo.get(exchange_id, exchange_id)
            continue

        # Upstream also sends its own ``exchange_mic`` (null today, after
        # stock_exchange_id): never let an empty one clobber the mapped MIC.
        if key == "exchange_mic" and not value:
            transformed.setdefault(key, value)
            continue

        transformed[key] = value

    return transformed


def _extract_stocks(data: Any) -> Any:
    """Extract the stock list from a flat list or dict-wrapped response."""
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        return data.get("data", data.get("stocks", data.get("results", [])))
    return []


def format_screener_results(
    data: Any,
    table_title: Optional[str] = None,
    page: int = 1,
    page_size: Optional[int] = None,
    total: Optional[int] = None,
) -> Dict[str, Any]:
    """Format stock screener API response as a viz-json table.

    Handles both flat list responses and dict wrappers (``data``, ``stocks``,
    or ``results`` keys).  Also handles the raw nested Intrinio shape where
    each item contains ``security`` + ``data[]`` sub-objects.

    When ``total`` is provided, ``data`` is treated as a single page slice and
    the title + a ``pagination`` block report the full match count and page
    position.
    """
    stocks = _extract_stocks(data)

    if not stocks:
        table = {
            "type": "table",
            "title": table_title or "Stock Screener Results",
            "data": {
                "headers": ["Message"],
                "rows": [["No matching securities found"]],
            },
        }
        result = with_chart_hints(table, DataCategory.KEY_VALUE)
        # The empty marker: the message row is the only content (plan 41, 25 M2a).
        result["empty"] = {"reason": "No matching securities found"}
        return result

    stocks = [_flatten_intrinio_item(s) if isinstance(s, dict) else s for s in stocks]

    if isinstance(stocks[0], dict):
        unique_exchange_ids: set[str] = set()
        exchange_memo: Dict[str, str] = {}
        map_stats = {"mapped": 0, "fallback": 0}
        stocks = [
            _transform_stock_row(
                stock,
                exchange_memo=exchange_memo,
                unique_exchange_ids=unique_exchange_ids,
                stats=map_stats,
            )
            if isinstance(stock, dict)
            else stock
            for stock in stocks
        ]

        seen: set = set()
        headers: List[str] = []
        for stock in stocks:
            for key in stock:
                if key not in seen:
                    seen.add(key)
                    headers.append(key)
        rows: List[List[str]] = []
        for stock in stocks:
            row: List[str] = []
            for header in headers:
                value = stock.get(header, "")
                if value is None:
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
    else:
        headers = ["Value"]
        rows = [[str(stock)] for stock in stocks]

    table = {
        "type": "table",
        "title": table_title or f"Stock Screener Results ({len(stocks)})",
        "data": {
            "headers": headers,
            "rows": rows,
        },
    }

    if total is not None:
        size = page_size or max(1, len(stocks))
        total_pages = max(1, -(-total // size))  # ceil division
        capped = "+" if total >= SCREENER_MAX_CACHE_ROWS else ""
        table["title"] = (
            table_title
            or f"Stock Screener Results ({total:,}{capped} matches — Page {page}/{total_pages})"
        )
        table["pagination"] = {
            "page": page,
            "pageSize": size,
            "totalResults": total,
            "totalPages": total_pages,
            "hasNextPage": page < total_pages,
        }

    result = with_chart_hints(table, DataCategory.COMPARISON, recommended="bar")
    notes = _scale_notes(stocks)
    if notes:
        result["notice"] = " ".join(notes)
    return result
