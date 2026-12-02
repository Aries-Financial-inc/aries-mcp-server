"""Prediction category and election-map reference tools on the primary server.

Both tools are read-only. Formatting and upstream calls live in
`prediction_reference.py`; this module only registers the tools and applies
`output_type`.
"""

from typing import Any, Dict, Optional

from internal.transport.mcp.output_formats import format_output

from .prediction_reference import (
    get_prediction_election_map_impl,
    list_prediction_categories_impl,
)
from .server import mcp
from .tool_description_registry import tool_options
from .tools_error_handler import safe_tool


def _output(viz_json: Dict[str, Any], output_type: int) -> Dict[str, Any]:
    """``format_output`` that keeps the payload's root fields.

    The markdown and chart converters render only the table, but these tools
    answer from root fields too: ``pagination``, ``metadata``, ``warnings`` and
    the projected ``data``. Carry them over so every output type has them.
    """
    extras = {k: v for k, v in viz_json.items() if k not in ("table", "chartHints")}
    return {**format_output(viz_json, output_type), **extras}


@mcp.tool(**tool_options("list_prediction_categories"))
@safe_tool
async def list_prediction_categories(output_type: int = 0) -> Dict[str, Any]:
    """List the active prediction-market category tree.

    Use each returned path unchanged as search_prediction_markets.category.

    Args:
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    return _output(await list_prediction_categories_impl(), output_type)


@mcp.tool(**tool_options("get_prediction_election_map"))
@safe_tool
async def get_prediction_election_map(
    cycle: int = 2026,
    state: Optional[str] = None,
    office: Optional[str] = None,
    race_type: Optional[str] = None,
    include_resolved: bool = True,
    include_non_front_runners: bool = False,
    limit: Optional[int] = None,
    cursor: Optional[str] = None,
    output_type: int = 0,
) -> Dict[str, Any]:
    """Read the election map with national control markets and complete state races.

    Large results paginate by whole state from one pinned snapshot; repeat the
    same filters with pagination.next_cursor. Prices can lag and do not declare
    an election winner.

    Args:
        cycle: Election year (default 2026).
        state: Two-letter code or full name of one of the 50 states (DC is excluded).
        office: Comma-separated subset of senate, governor, house.
        race_type: Comma-separated subset of general, special, primary_d,
            primary_r, primary_open, runoff.
        include_resolved: Keep resolved races (default true).
        include_non_front_runners: Keep candidates who are not front-runners (default false).
        limit: States per page, 1-50 (default 10). Ignored when state is set.
        cursor: pagination.next_cursor from the previous page, with the same filters.
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    result = await get_prediction_election_map_impl(
        cycle,
        state,
        office,
        race_type,
        include_resolved,
        include_non_front_runners,
        limit,
        cursor,
    )
    return _output(result, output_type)
