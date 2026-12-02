"""Viz-JSON formatters for watchlist tools.

Watchlists are simple named lists of symbols with no chart compatibility, so
every formatter here wraps its table with the KEY_VALUE data category (no chart
hints). Both the single-watchlist and multi-watchlist views share the same
columns so the `id` stays visible for follow-up read/update/delete calls.
"""

from typing import Any, Dict, List, Optional

from internal.transport.mcp.formatters.chart_hints import (
    DataCategory,
    with_chart_hints,
)

_HEADERS = ["ID", "Name", "# Symbols", "Symbols"]


def _watchlist_row(watchlist: Dict[str, Any]) -> List[str]:
    """Build one table row [ID, Name, # Symbols, Symbols] from a watchlist dict."""
    symbols = watchlist.get("symbols") or []
    return [
        str(watchlist.get("id", "") or ""),
        watchlist.get("name", "") or "",
        str(len(symbols)),
        ", ".join(str(s) for s in symbols),
    ]


def format_watchlist(
    watchlist: Dict[str, Any], table_title: Optional[str] = None
) -> Dict[str, Any]:
    """Format a single watchlist as a one-row viz-json table.

    Used by create/get/update/delete, all of which return the affected
    watchlist. Keeping ``id`` in the row lets the model chain follow-up calls.

    On create/update the server validates symbols against the equity cache,
    saves only the valid ones, and returns the rejected tickers in
    ``invalid_symbols``. Surface those in the title so the caller (and the user)
    can tell that some symbols were skipped rather than silently saved.
    """
    title = table_title or "Watchlist"
    invalid = watchlist.get("invalid_symbols") or []
    if invalid:
        title = f"{title} — not found, skipped: {', '.join(str(s) for s in invalid)}"

    table = {
        "type": "table",
        "title": title,
        "data": {"headers": _HEADERS, "rows": [_watchlist_row(watchlist)]},
    }
    return with_chart_hints(table, DataCategory.KEY_VALUE)


def format_watchlists(
    watchlists: List[Dict[str, Any]], table_title: Optional[str] = None
) -> Dict[str, Any]:
    """Format a list of watchlists as a viz-json table (one row per watchlist)."""
    if not watchlists:
        table = {
            "type": "table",
            "title": table_title or "Watchlists",
            "data": {"headers": ["Message"], "rows": [["No watchlists found"]]},
        }
        return with_chart_hints(table, DataCategory.KEY_VALUE)

    table = {
        "type": "table",
        "title": table_title or "Watchlists",
        "data": {"headers": _HEADERS, "rows": [_watchlist_row(w) for w in watchlists]},
    }
    return with_chart_hints(table, DataCategory.KEY_VALUE)
