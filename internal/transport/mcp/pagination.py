"""Standardised MCP-side pagination helpers.

The backend does not support filter query params for any of the
filter-bearing endpoints we proxy. To make filtering correct we have to
fetch the *full* dataset for the requested window, apply filters against
the accumulated list, and only then paginate back to the LLM.

This module owns two responsibilities:

1. :func:`fetch_all_pages` walks backend keyset pagination and accumulates
   rows up to a bounded cap, so client-side filters see the complete
   universe rather than just page 1.

2. :func:`mcp_paginate` slices the *filtered* list for the LLM-facing
   response and issues an opaque MCP cursor.

Tool handlers wire these together; the existing filter helpers in
``filters.py`` and ``filter_utils/*`` are unchanged — they already operate
on lists, so we just feed them a complete list.
"""

from __future__ import annotations

import base64
import binascii
from dataclasses import dataclass
from typing import Any, Iterable, Optional, Tuple
from urllib.parse import parse_qs, urlparse

from internal.infra.finance_api.http_context import get_tool_provenance, record_upstream_truncation
from internal.infra.observability import get_logger

from .filter_utils import LIST_KEYS, extract_list
from .tool_contract import sanitize_url_path
from .tools_common import api_request

logger = get_logger(__name__)


# ---------------------------------------------------------------------------
# Backend pagination — fetch all pages within a window
# ---------------------------------------------------------------------------

DEFAULT_MAX_PAGES = 20
DEFAULT_PAGE_LIMIT = 500


@dataclass
class FetchResult:
    """What :func:`fetch_all_pages` returns to the caller."""

    rows: list
    pages_walked: int
    truncated: bool                   # max_pages tripped before backend exhausted
    backend_next_cursor: Any = None   # last cursor backend gave us (diagnostics)
    raw_first_page: Any = None        # first page's full dict — for callers that
                                      # need wrapper metadata (e.g. symbol/atDate)


def _next_token(data: Any, next_cursor_field: str, next_style: str) -> Any:
    """The next-page token from one response (plan 41/21 F1).

    ``nextCursor`` reads the named field. ``nextUrl`` reads the ``next`` query
    parameter of the URL in ``nextUrl`` (finance.dev pages use ``?next=<token>``).
    """
    if not isinstance(data, dict):
        return None
    if next_style == "nextUrl":
        values = parse_qs(urlparse(data.get("nextUrl") or "").query).get("next")
        return values[0] if values else None
    return data.get(next_cursor_field)


def completeness_note(pages_walked: int, fetched_count: int) -> dict:
    """The note for a walk that hit the page cap (plan 41/21 F3)."""
    return {
        "upstream_pages_walked": pages_walked,
        "fetched_count": fetched_count,
        "note": (
            "Partial upstream dataset: the page limit was reached. Filters apply only to "
            "fetched records; missing matches do not prove that no matching events or "
            "observations exist."
        ),
    }


def completeness_of(fetched: FetchResult) -> Optional[dict]:
    return completeness_note(fetched.pages_walked, len(fetched.rows)) if fetched.truncated else None


def page_cap_note() -> Optional[dict]:
    """The page-cap note for the current tool call, from its recorded evidence.

    Cache hits replay the stored evidence (``record_cached_completeness``), so the
    note is right on hits too. Use this for walks that page inside a helper.
    """
    provenance = get_tool_provenance()
    completeness = (provenance.completeness if provenance else None) or {}
    for dataset in completeness.get("datasets") or []:
        if isinstance(dataset, dict) and dataset.get("reason") == "upstream_page_cap":
            return completeness_note(dataset["pages_walked"], dataset["fetched_count"])
    return None


async def fetch_all_pages(
    *,
    path: str,
    base_params: Optional[dict] = None,
    method: str = "GET",
    list_keys: Tuple[str, ...] = LIST_KEYS,
    cursor_param: str = "cursor",
    next_cursor_field: str = "nextCursor",
    limit_param: str = "limit",
    page_limit: int = DEFAULT_PAGE_LIMIT,
    max_pages: int = DEFAULT_MAX_PAGES,
    headers: Optional[dict] = None,
    next_style: str = "nextCursor",
) -> FetchResult:
    """Walk backend pagination, accumulating rows under one of ``list_keys``.

    Backends in this fleet use a variety of keyset cursors. The defaults
    cover the common case (``?cursor=…&limit=…`` request, ``nextCursor``
    response field). Per-tool overrides cover the outliers.

    Args:
        path: Upstream HTTP path (passed to :func:`api_request`).
        base_params: Window/scope params (date range, symbol, …). The cursor
            and limit are added per iteration and must not appear here.
        method: HTTP verb. Defaults to ``GET``; some backends use ``POST``
            with a search body — pass ``json=`` via ``base_params`` then.
        list_keys: Wrapper keys to look for when unwrapping list payloads.
            Defaults to the union used across the fleet.
        cursor_param: Query-string name for the cursor (default ``cursor``).
        next_cursor_field: Response field that carries the next-page cursor
            (default ``nextCursor``).
        limit_param: Query-string name for the page-size hint
            (default ``limit``).
        page_limit: Hint for the server about page size. The server still
            decides; we accept whatever it returns.
        max_pages: Cap on backend round-trips. ``max_pages × page_limit``
            is the worst-case row count seen by downstream filters.
        headers: Optional extra request headers.

    Returns:
        A :class:`FetchResult` with the accumulated rows, walked-page count,
        and truncation flag. ``rows`` is empty when the first request fails
        upstream (the exception is re-raised — callers see normal error
        propagation via ``api_request``).
    """
    params: dict = dict(base_params or {})
    cursor: Any = None
    rows: list = []
    first_page: Any = None
    pages = 0
    last_next_cursor: Any = None

    while True:
        iter_params = dict(params)
        if cursor is not None:
            iter_params[cursor_param] = cursor
        if limit_param and page_limit:
            iter_params.setdefault(limit_param, page_limit)

        kwargs: dict = {"params": iter_params}
        if headers:
            kwargs["headers"] = headers

        resp = await api_request(method, path, **kwargs)
        resp.raise_for_status()
        data = resp.json()
        if first_page is None:
            first_page = data

        page_rows = extract_list(data, keys=list_keys)
        rows.extend(page_rows)
        pages += 1

        last_next_cursor = _next_token(data, next_cursor_field, next_style)

        if not last_next_cursor:
            return FetchResult(
                rows=rows,
                pages_walked=pages,
                truncated=False,
                backend_next_cursor=None,
                raw_first_page=first_page,
            )

        if pages >= max_pages:
            record_upstream_truncation(pages_walked=pages, fetched_count=len(rows))
            logger.warning(
                "fetch_all_pages: truncated at %d pages (path=%s, "
                "rows=%d) — raise max_pages or "
                "narrow the window for completeness",
                pages, sanitize_url_path(path), len(rows),
            )
            return FetchResult(
                rows=rows,
                pages_walked=pages,
                truncated=True,
                backend_next_cursor=last_next_cursor,
                raw_first_page=first_page,
            )

        cursor = last_next_cursor


# ---------------------------------------------------------------------------
# MCP-side pagination — slice the filtered list for the LLM
# ---------------------------------------------------------------------------

DEFAULT_MCP_PAGE_SIZE = 50
MAX_MCP_PAGE_SIZE = 500

_CURSOR_PREFIX = "mcp:"


def _encode_cursor(offset: int) -> str:
    """Encode an offset as an opaque base64 token, prefixed to distinguish
    from any legacy int64 cursors the LLM might still have cached."""
    raw = f"{_CURSOR_PREFIX}{offset}".encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _decode_cursor(token: Any) -> int:
    """Decode an MCP cursor token. Returns 0 on any malformed input.

    We tolerate cursors from older clients that still passed raw int64
    backend cursors: those decode to 0 (i.e. start from the top), which is
    the safe behaviour rather than a hard error.
    """
    if token is None or token == "":
        return 0
    if isinstance(token, int):
        # Legacy backend cursor — interpret as "give me the first page".
        return 0
    try:
        padding = "=" * (-len(token) % 4)
        decoded = base64.urlsafe_b64decode(token + padding).decode("utf-8")
    except (binascii.Error, UnicodeDecodeError, TypeError):
        return 0
    if not decoded.startswith(_CURSOR_PREFIX):
        return 0
    try:
        return max(0, int(decoded[len(_CURSOR_PREFIX):]))
    except ValueError:
        return 0


def mcp_paginate(
    rows: list,
    *,
    cursor: Any = None,
    limit: Optional[int] = None,
) -> Tuple[list, Optional[str], int]:
    """Slice ``rows`` for the MCP-facing response.

    Args:
        rows: The fully-filtered, fully-fetched dataset.
        cursor: Opaque cursor from a previous response (or ``None``).
        limit: Caller-supplied page size; clamped to ``MAX_MCP_PAGE_SIZE``.

    Returns:
        Tuple ``(page, next_cursor, total)`` where ``page`` is the slice
        to render, ``next_cursor`` is the token to issue back to the
        caller (``None`` when exhausted), and ``total`` is ``len(rows)``.
    """
    total = len(rows)
    if not rows:
        return [], None, 0

    page_size = limit if isinstance(limit, int) and limit > 0 else DEFAULT_MCP_PAGE_SIZE
    page_size = min(page_size, MAX_MCP_PAGE_SIZE)

    offset = _decode_cursor(cursor)
    end = offset + page_size
    page = rows[offset:end]

    next_cursor = _encode_cursor(end) if end < total else None
    return page, next_cursor, total


# ---------------------------------------------------------------------------
# Convenience: build a truncation notice the formatter can prepend
# ---------------------------------------------------------------------------

TRUNCATION_NOTE_TEMPLATE = (
    "Showing first {limit:,} of {plus_more} records — narrow the date "
    "window or apply a more selective filter for completeness."
)


def truncation_note(
    *,
    pages_walked: int,
    page_limit: int = DEFAULT_PAGE_LIMIT,
) -> str:
    """Return a one-line human-readable truncation explanation."""
    limit = pages_walked * page_limit
    return TRUNCATION_NOTE_TEMPLATE.format(
        limit=limit,
        plus_more=f"{limit:,}+",
    )


# ---------------------------------------------------------------------------
# One bounded page for list tools (plan 41, 25 M3)
# ---------------------------------------------------------------------------

DEFAULT_LIST_PAGE_SIZE = 50
MAX_LIST_PAGE_SIZE = 100


def page_window(rows, page=None, limit=None):
    """One page of an already-filtered list, with the financials pagination keys."""
    size = min(max(int(limit or DEFAULT_LIST_PAGE_SIZE), 1), MAX_LIST_PAGE_SIZE)
    page = max(int(page or 1), 1)
    total = len(rows)
    total_pages = max(1, -(-total // size))
    start = (page - 1) * size
    meta = {"page": page, "pageSize": size, "totalResults": total,
            "totalPages": total_pages, "hasNextPage": page < total_pages}
    return rows[start:start + size], meta


def attach_pagination(envelope, meta):
    """Set table.pagination, and add a page note to the title when there are several pages."""
    table = envelope.get("table")
    if isinstance(table, dict):
        table["pagination"] = meta
        if meta["totalPages"] > 1:
            table["title"] = (f'{table["title"]} — page {meta["page"]} of {meta["totalPages"]} '
                              f'({meta["totalResults"]} total)')
    return envelope
