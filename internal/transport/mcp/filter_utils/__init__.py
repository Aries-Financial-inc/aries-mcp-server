"""Per-tool-file filter helpers.

The base filter vocabulary (status / side / numeric ranges / dates / sort) lives
in :mod:`internal.transport.mcp.filters`. This package layers *tool-specific*
helpers on top — schema-aware bits that don't fit a generic dispatcher
(e.g. deriving LONG/SHORT from a position's quantity sign, computing an order's
notional from cumQty × avgPrice, or unwrapping a list out of a payload dict).

One submodule per ``tools_*.py`` file that needs schema-aware logic.
Truly-generic list payload helpers live here at the package root.
"""

from typing import Any, Tuple


__all__ = ["LIST_KEYS", "extract_list", "replace_list"]


LIST_KEYS: Tuple[str, ...] = (
    "data", "results", "items", "stocks", "tickers",
    "events", "news", "articles", "calendar", "filings",
    "transcripts", "holdings", "positions", "constituents",
)


def extract_list(data: Any, keys: Tuple[str, ...] = LIST_KEYS) -> list:
    """Pull the inner list out of a list-or-dict-with-list-key payload.

    Used by tools whose upstream API returns ``{"results": [...]}`` (or one of
    the other common wrapper keys). Returns ``[]`` for unrecognised shapes so
    the caller can run ``apply_filters`` safely and then bail out via
    :func:`replace_list` if it really was non-list data.

    Walks one level into a dict-valued wrapper key for shapes like
    ``{"data": {"holdings": [...]}}`` — without this descent the inner list
    is never seen and filtering silently no-ops against the full payload.
    """
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        for k in keys:
            v = data.get(k)
            if isinstance(v, list):
                return v
        for k in keys:
            v = data.get(k)
            if isinstance(v, dict):
                inner = extract_list(v, keys)
                if inner:
                    return inner
    return []


def replace_list(data: Any, new_list: list, keys: Tuple[str, ...] = LIST_KEYS) -> Any:
    """Inverse of :func:`extract_list` — put the filtered list back where it came from.

    Mirrors :func:`extract_list`'s one-level descent so the filtered list is
    written back at the same depth it was read from.
    """
    if isinstance(data, list):
        return new_list
    if isinstance(data, dict):
        for k in keys:
            if isinstance(data.get(k), list):
                return {**data, k: new_list}
        for k in keys:
            v = data.get(k)
            if isinstance(v, dict):
                replaced = replace_list(v, new_list, keys)
                if replaced is not v:
                    return {**data, k: replaced}
    return data
