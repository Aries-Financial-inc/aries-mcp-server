"""Screener Tools for Finance.dev API.

This module contains the stock screener tool powered by the Intrinio Security
Screener API v2.  The tool description is dynamically generated from the
screener tag registry so the MCP client LLM can construct Intrinio-native
clause/operator JSON directly — zero inner LLM calls, zero extra latency.

A companion ``list_screener_tags`` tool exposes the full tag catalog on
demand so the ``screen_stocks`` description can stay lightweight (~1 000
tokens) while still giving the LLM access to all 353 tags when needed.
"""

import hashlib
import json
from functools import partial
from typing import Any, Awaitable, Callable, Dict, List, Optional, Union

from internal.config import get_config
from internal.data.screener_tags import (
    get_category_counts,
    get_category_names,
    get_full_tag_summary,
)
from internal.domain.screener_schema import build_screener_tool_description
from internal.domain.sector_taxonomy import SCREENER_SECTORS, canonical_screener_sector
from internal.infra.observability import get_logger
from internal.transport.mcp.formatters.screener import (
    SCREENER_MAX_CACHE_ROWS,
    _flatten_intrinio_item,
    format_screener_results,
)

from .pagination_cache import make_cache_key, paginated_fetch
from .server import mcp
from .tools_common import api_request
from .tool_description_registry import tool_options
from .tools_error_handler import safe_tool

logger = get_logger(__name__)


def _coerce_list(value: Any, name: str) -> Union[list, str]:
    """Coerce a value to a list, parsing JSON strings if needed.

    LLMs sometimes pass complex parameters as JSON strings instead of
    native arrays.  Returns the parsed list on success, or an error
    message string on failure.
    """
    if isinstance(value, list):
        return value
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
            if isinstance(parsed, list):
                return parsed
            return f"{name} must be a JSON array, got {type(parsed).__name__}"
        except json.JSONDecodeError as exc:
            return f"{name} is not valid JSON: {exc}"
    return f"{name} must be a list, got {type(value).__name__}"


SCREENER_MAX_PAGE_SIZE: int = 50_000
# Plan 41/26 C3b: at most this many per-clause counts on a zero screen.
_ZERO_PROBE_LIMIT: int = 3

# Display pagination: the full match set is fetched upstream in one shot
# (the API has no server-side pagination), cached, and sliced into pages here.
SCREENER_DEFAULT_PAGE_SIZE: int = 50
SCREENER_MAX_DISPLAY_PAGE_SIZE: int = 500

_VALID_CLAUSE_OPERATORS = frozenset({"eq", "gt", "gte", "lt", "lte", "contains"})
_VALID_GROUP_OPERATORS = frozenset({"AND", "OR", "NOT"})
_VALID_ORDER_DIRECTIONS = frozenset({"asc", "desc"})

# The sector vocabularies live in internal/domain/sector_taxonomy.py.
# SCREENER_SECTORS stays importable from here (tests import it).


def _normalize_sector_clause(clause: dict, index: int) -> Optional[str]:
    """Rewrite a ``sector eq <value>`` clause onto the screener vocabulary.

    Returns an error message when the value maps to no screener sector.
    """
    if clause["field"] != "sector" or clause["operator"] != "eq":
        return None
    sector = canonical_screener_sector(clause["value"])
    if sector is None:
        return (
            f"clauses[{index}].value '{clause['value']}' is not a screener sector. "
            f"Must be one of: {', '.join(SCREENER_SECTORS)}. "
            "Energy, Real Estate and Manufacturing are industry_category values, not sectors."
        )
    clause["value"] = sector
    return None


def _validate_clauses(clauses: List[dict]) -> Optional[str]:
    """Validate a list of clause dicts. Returns error message or None.

    Also coerces each clause's ``value`` to a string (the API requires strings)
    and canonicalises ``sector`` values onto the screener's vocabulary.
    """
    for i, clause in enumerate(clauses):
        if not isinstance(clause, dict):
            return f"clauses[{i}] must be an object"
        missing = {"field", "operator", "value"} - clause.keys()
        if missing:
            return f"clauses[{i}] missing required keys: {', '.join(sorted(missing))}"
        if clause["operator"] not in _VALID_CLAUSE_OPERATORS:
            return (
                f"clauses[{i}].operator '{clause['operator']}' is invalid. "
                f"Must be one of: {', '.join(sorted(_VALID_CLAUSE_OPERATORS))}"
            )
        clause["value"] = str(clause["value"])
        err = _normalize_sector_clause(clause, i)
        if err:
            return err
    return None


_MAX_GROUP_DEPTH = 5


def _validate_single_group(group: dict, index: int, _depth: int) -> Optional[str]:
    """Validate a single group dict's structure and children. Returns error message or None."""
    if not isinstance(group, dict):
        return f"groups[{index}] must be an object"
    if "operator" not in group:
        return f"groups[{index}] missing required key: operator"
    if group["operator"] not in _VALID_GROUP_OPERATORS:
        return (
            f"groups[{index}].operator '{group['operator']}' is invalid. "
            f"Must be one of: {', '.join(sorted(_VALID_GROUP_OPERATORS))}"
        )
    if "clauses" not in group and "groups" not in group:
        return f"groups[{index}] must have at least 'clauses' or 'groups'"
    if "clauses" in group:
        err = _validate_clauses(group["clauses"])
        if err:
            return f"groups[{index}].{err}"
    if "groups" in group:
        err = _validate_groups(group["groups"], _depth + 1)
        if err:
            return f"groups[{index}].{err}"
    return None


def _validate_groups(groups: List[dict], _depth: int = 0) -> Optional[str]:
    """Recursively validate a list of group dicts. Returns error message or None."""
    if _depth >= _MAX_GROUP_DEPTH:
        return f"groups nesting exceeds maximum depth of {_MAX_GROUP_DEPTH}"
    for i, group in enumerate(groups):
        err = _validate_single_group(group, i, _depth)
        if err:
            return err
    return None


def _validation_error(message: str) -> Dict[str, Any]:
    """Build a standardized validation error response."""
    return {"error": "ValidationError", "message": message}


def _validate_screen_inputs(
    operator: str,
    clauses: Any,
    groups: Optional[Any],
    order_direction: Optional[str],
) -> Optional[Dict[str, Any]]:
    """Validate all screen_stocks inputs. Returns an error dict or None."""
    if operator not in _VALID_GROUP_OPERATORS:
        return _validation_error(
            f"operator '{operator}' is invalid. "
            f"Must be one of: {', '.join(sorted(_VALID_GROUP_OPERATORS))}"
        )
    if not clauses and not groups:
        return _validation_error("At least one clause or group is required.")
    if clauses:
        err = _validate_clauses(clauses)
        if err:
            return _validation_error(err)
    if groups:
        err = _validate_groups(groups)
        if err:
            return _validation_error(err)
    if order_direction is not None and order_direction not in _VALID_ORDER_DIRECTIONS:
        return _validation_error(
            f"order_direction '{order_direction}' is invalid. "
            f"Must be one of: {', '.join(sorted(_VALID_ORDER_DIRECTIONS))}"
        )
    return None


def _build_screener_params(
    page_size: Optional[int],
    sort_by_tag: Optional[str],
    order_direction: Optional[str],
    primary_only: Optional[bool],
) -> Dict[str, Any]:
    """Build the query-string params dict for the screener API call."""
    params: Dict[str, Any] = {}
    if page_size is not None:
        params["page_size"] = max(1, min(page_size, SCREENER_MAX_PAGE_SIZE))
    if sort_by_tag is not None:
        params["order_column"] = sort_by_tag
    if order_direction is not None:
        params["order_direction"] = order_direction
    if primary_only is not None:
        params["primary_only"] = str(primary_only).lower()
    return params


def _extract_screener_items(data: Any) -> List[Any]:
    """Extract the match list from a screener API response body."""
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        return data.get("data", data.get("stocks", data.get("results", []))) or []
    return []


def _screener_cache_key(
    body: Dict[str, Any],
    sort_by_tag: Optional[str],
    order_direction: Optional[str],
    primary_only: bool,
) -> str:
    """Build a cache key that uniquely identifies a screener result snapshot.

    Sort order and primary_only change the fetched dataset, so they are part
    of the key alongside the query body.
    """
    payload = json.dumps(
        {
            "body": body,
            "sort": sort_by_tag,
            "dir": order_direction,
            "primary": primary_only,
        },
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )
    digest = hashlib.sha256(payload.encode()).hexdigest()[:24]
    return make_cache_key("screener", digest)


def _leaf_clauses(clauses: Any, groups: Any) -> List[dict]:
    """Every clause in a screen: top-level clauses first, then group clauses in order."""
    leaves = list(clauses or [])
    for group in groups or []:
        leaves.extend(_leaf_clauses(group.get("clauses"), group.get("groups")))
    return leaves


def _describe_clause(clause: dict) -> str:
    return f"{clause['field']} {clause['operator']} {clause['value']}"


async def _probe_clauses_alone(
    fetch_screen: Callable[[Dict[str, Any], Dict[str, Any]], Awaitable[List[Any]]],
    clauses: List[dict],
    sort_by_tag: Optional[str],
    order_direction: Optional[str],
    primary_only: bool,
    display_size: int,
) -> str:
    """Count each top-level clause on its own, at most three screener calls.

    ``fetch_screen`` is the screen's own upstream fetch. The probes use the same
    sort and primary_only as the screen. A probe that fails is reported as not
    probed, never as a zero count.
    """
    parts: List[str] = []
    for index, clause in enumerate(clauses):
        described = _describe_clause(clause)
        if index >= _ZERO_PROBE_LIMIT:
            parts.append(f"{described} not probed")
            continue
        body = {"operator": "AND", "clauses": [clause]}
        params = _build_screener_params(
            SCREENER_MAX_PAGE_SIZE, sort_by_tag, order_direction, primary_only
        )
        cache_key = _screener_cache_key(body, sort_by_tag, order_direction, primary_only)
        try:
            _, count, _ = await paginated_fetch(
                base_key=cache_key,
                active_key=cache_key,
                page=1,
                limit=display_size,
                fetch_fn=partial(fetch_screen, body, params),
            )
        except Exception:
            logger.warning("screener zero-result probe failed", exc_info=True)
            parts.append(f"{described} not probed")
            continue
        parts.append(f"{described} {count:,}")
    return "; ".join(parts)


@mcp.tool(**tool_options("screen_stocks", description=build_screener_tool_description()))
@safe_tool
async def screen_stocks(
    operator: str,
    clauses: Any,
    groups: Optional[Any] = None,
    page: int = 1,
    page_size: Optional[int] = None,
    sort_by_tag: Optional[str] = None,
    order_direction: Optional[str] = None,
    primary_only: Optional[bool] = None,
) -> Dict[str, Any]:

    # Coerce JSON strings to lists (LLMs may serialize arrays as strings)
    result = _coerce_list(clauses, "clauses")
    if isinstance(result, str):
        return _validation_error(result)
    clauses = result

    if groups is not None:
        result = _coerce_list(groups, "groups")
        if isinstance(result, str):
            return _validation_error(result)
        groups = result

    validation_err = _validate_screen_inputs(operator, clauses, groups, order_direction)
    if validation_err:
        return validation_err

    page = max(1, page)
    display_size = (
        SCREENER_DEFAULT_PAGE_SIZE
        if page_size is None
        else max(1, min(page_size, SCREENER_MAX_DISPLAY_PAGE_SIZE))
    )
    if primary_only is None:
        primary_only = True

    body: Dict[str, Any] = {"operator": operator, "clauses": clauses}
    if groups:
        body["groups"] = groups

    # The upstream API has no server-side pagination: page_size is only an
    # upper bound on the returned match set. Fetch the full set once,
    # cache it, and slice display pages locally.
    params = _build_screener_params(
        SCREENER_MAX_PAGE_SIZE, sort_by_tag, order_direction, primary_only
    )
    cache_key = _screener_cache_key(body, sort_by_tag, order_direction, primary_only)

    async def _fetch_screen(
        body: Dict[str, Any] = body, params: Dict[str, Any] = params,
    ) -> List[Any]:
        # POST-shaped pure read. The defaults are the screen's own body and
        # params; a probe passes its own.
        response = await api_request(
            "POST", "/v1/stock/screener", json=body, params=params,
        )
        response.raise_for_status()
        items = _extract_screener_items(response.json())
        # Flatten before caching: smaller Mongo documents (16MB doc cap)
        # and page slices are already render-ready.
        flattened = [
            _flatten_intrinio_item(i) if isinstance(i, dict) else i for i in items
        ]
        return flattened[:SCREENER_MAX_CACHE_ROWS]

    page_data, total, page = await paginated_fetch(
        base_key=cache_key,
        active_key=cache_key,
        page=page,
        limit=display_size,
        fetch_fn=partial(_fetch_screen, body, params),
    )

    # A zero screen names every clause and does not blame one: the upstream answer
    # does not show which clause, if any, excludes the matches.
    leaves = _leaf_clauses(clauses, groups)
    table_title = None
    zero_notice = None
    if total == 0 and len(leaves) >= 2:
        described = "; ".join(_describe_clause(c) for c in leaves)
        base = "Stock Screener Results"
        counts = ""
        if get_config().server.screener_zero_probes_enabled and clauses:
            counts = " — per clause alone: " + await _probe_clauses_alone(
                _fetch_screen, clauses, sort_by_tag, order_direction, primary_only,
                display_size,
            )
        table_title = (
            f"{base} — 0 matches for all {len(leaves)} clauses ({described}){counts}"
        )
        zero_notice = (
            f"0 matches for all {len(leaves)} clauses ({described}). "
            "This result does not show which clause, if any, excludes them."
        )

    result = format_screener_results(
        page_data,
        table_title=table_title,
        page=page,
        page_size=display_size,
        total=total,
    )
    if zero_notice:
        result["notice"] = " ".join(n for n in (zero_notice, result.get("notice")) if n)
        if "empty" in result:
            result["empty"]["reason"] = zero_notice
    return result


@mcp.tool(
    **tool_options(
        "list_screener_tags",
        description=(
            "List all available screener tags that can be used as 'field' values "
            "in the screen_stocks tool. Without a category, returns only the category names and "
            "tag counts. With a category, returns that category's tags with tag name, label and "
            "units. Categories: "
            + ", ".join(get_category_names())
            + ". Call before screen_stocks when the user asks for a metric outside the common tags."
        ),
    )
)
@safe_tool
async def list_screener_tags(
    category: Optional[str] = None,
) -> Dict[str, Any]:
    """Return the full screener tag catalog, optionally filtered by category."""
    try:
        summary = get_category_counts() if not category else get_full_tag_summary(category=category)
        return {"type": "text", "text": summary}
    except Exception as e:
        error_response = {
            "error": str(type(e).__name__),
            "message": str(e),
        }
        logger.error("Exception in list_screener_tags", exc_info=True, **error_response)
        return error_response
