"""Watchlist Tools for the Aries Config Service.

CRUD tools over ``/v1/config/watchlist`` — create, list, read, update, and
delete a user's saved symbol watchlists. These route through the shared
``api_request`` helper (same backend / credentials as every other tool).
"""

import json
from typing import Any, Dict, List, Optional, Union

from internal.infra.observability import get_logger
from internal.transport.mcp.formatters.watchlist import (
    format_watchlist,
    format_watchlists,
)
from internal.transport.mcp.output_formats import format_output
from .tools_common import api_request
from .tool_description_registry import tool_options
from .server import mcp
from .tools_error_handler import safe_tool

logger = get_logger(__name__)

_MAX_NAME_LEN = 12


def _as_symbol_list(value: Union[List[str], str, None]) -> Optional[List[str]]:
    """Normalize a symbols argument into a clean list of tickers, or ``None``.

    LLMs (especially smaller models) frequently pass list params as a plain
    string instead of a JSON array — a single ticker (``"AAPL"``), a
    comma/space-separated string (``"AAPL, MSFT NVDA"``), or a JSON-array string
    (``'["AAPL","MSFT"]'``). Accept all of these so the tool doesn't hard-fail
    on a Pydantic ``list_type`` validation error. Returns ``None`` when there is
    nothing to send (empty/whitespace input or an empty list).
    """
    if value is None:
        return None
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        if text.startswith("["):
            try:
                parsed = json.loads(text)
                if isinstance(parsed, list):
                    value = parsed
            except json.JSONDecodeError:
                pass
        if isinstance(value, str):
            # single ticker, or comma/whitespace-separated list
            value = value.replace(",", " ").split()
    cleaned = [str(item).strip() for item in value if str(item).strip()]
    return cleaned or None


@mcp.tool(**tool_options("create_watchlist"))
@safe_tool
async def create_watchlist(
    name: str,
    symbols: Optional[Union[List[str], str]] = None,
    output_type: int = 0,
) -> Dict[str, Any]:
    """Create a new watchlist.

    Symbols are validated server-side (case is normalised); unknown tickers are
    skipped and only valid ones are saved. Any skipped tickers are surfaced in
    the returned table title.

    Args:
        name: User-facing watchlist name (e.g. "Tech Stocks"). Required.
            Max 12 characters.
        symbols: Ticker symbols to save. Preferably a list (e.g. ["AAPL",
            "MSFT"]), but a comma-separated string ("AAPL,MSFT") is also
            accepted. Optional — omit or pass [] to create an empty watchlist.
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    if len(name) > _MAX_NAME_LEN:
        raise ValueError(
            f"Watchlist name must be at most {_MAX_NAME_LEN} characters."
        )
    body = {"name": name, "symbols": _as_symbol_list(symbols) or []}
    response = await api_request("POST", "/v1/config/watchlist", json=body)
    response.raise_for_status()
    data = response.json()
    return format_output(format_watchlist(data), output_type)


@mcp.tool(**tool_options("get_watchlists"))
@safe_tool
async def get_watchlists(output_type: int = 0) -> Dict[str, Any]:
    """Get all watchlists for the authenticated user.

    Args:
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    response = await api_request("GET", "/v1/config/watchlist")
    response.raise_for_status()
    data = response.json()

    # Response shape: {"user_id": ..., "watchlist": [{id, name, symbols}, ...]}.
    # Be defensive about the wrapper key and a bare-list fallback.
    if isinstance(data, dict):
        watchlists = data.get("watchlist") or data.get("watchlists") or []
    elif isinstance(data, list):
        watchlists = data
    else:
        watchlists = []

    return format_output(format_watchlists(watchlists), output_type)


@mcp.tool(**tool_options("get_watchlist"))
@safe_tool
async def get_watchlist(watchlist_id: str, output_type: int = 0) -> Dict[str, Any]:
    """Get a single watchlist by its numeric ID.

    Args:
        watchlist_id: Numeric watchlist ID (the `id` from a create/list response).
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    response = await api_request("GET", f"/v1/config/watchlist/{watchlist_id}")
    response.raise_for_status()
    data = response.json()
    return format_output(format_watchlist(data), output_type)


@mcp.tool(**tool_options("update_watchlist"))
@safe_tool
async def update_watchlist(
    watchlist_id: str,
    name: Optional[str] = None,
    add_symbols: Optional[Union[List[str], str]] = None,
    remove_symbols: Optional[Union[List[str], str]] = None,
    output_type: int = 0,
) -> Dict[str, Any]:
    """Update a watchlist: rename and/or add/remove symbols.

    At least one of name / add_symbols / remove_symbols must be provided.

    Args:
        watchlist_id: Numeric watchlist ID to update. Required.
        name: New name for the watchlist (optional). Max 12 characters.
        add_symbols: Symbols to add; duplicates and unknown tickers are skipped
            server-side, and any skipped ones are surfaced in the returned table
            title. Preferably a list (["AAPL", "MSFT"]), but a comma-separated
            string ("AAPL,MSFT") is also accepted (optional).
        remove_symbols: Symbols to remove; case-insensitive. Accepts a list or a
            comma-separated string (optional).
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    if name is not None and len(name) > _MAX_NAME_LEN:
        raise ValueError(
            f"Watchlist name must be at most {_MAX_NAME_LEN} characters."
        )

    add = _as_symbol_list(add_symbols)
    remove = _as_symbol_list(remove_symbols)

    body: Dict[str, Any] = {}
    if name is not None:
        body["name"] = name
    if add is not None:
        body["add_symbols"] = add
    if remove is not None:
        body["remove_symbols"] = remove

    if not body:
        raise ValueError(
            "Provide at least one of: name, add_symbols, remove_symbols"
        )

    response = await api_request(
        "PATCH", f"/v1/config/watchlist/{watchlist_id}", json=body
    )
    response.raise_for_status()
    data = response.json()
    return format_output(format_watchlist(data), output_type)


@mcp.tool(**tool_options("delete_watchlist"))
@safe_tool
async def delete_watchlist(watchlist_id: str, output_type: int = 0) -> Dict[str, Any]:
    """Delete a watchlist by ID.

    If this is the user's ONLY remaining watchlist, the server does not delete
    it — it resets it to a default empty state (name "Default", symbols cleared).
    The response returns the affected watchlist so the caller can tell whether it
    was deleted or reset by inspecting the returned name/symbols.

    Args:
        watchlist_id: Numeric watchlist ID to delete. Required.
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    response = await api_request("DELETE", f"/v1/config/watchlist/{watchlist_id}")
    response.raise_for_status()
    data = response.json()
    return format_output(format_watchlist(data), output_type)
