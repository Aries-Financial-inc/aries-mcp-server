"""Prediction category and election-map reference reads.

Plain Python (no FastMCP import). The election map sends conditional GETs and
paginates whole states from one pinned response, so a cursor walk cannot mix
map versions. Snapshots and ETag entries live in bounded in-process caches; a
cursor is only valid on the replica that issued it.
"""

from __future__ import annotations

import asyncio
import json
import secrets
import time
from collections import OrderedDict
from dataclasses import dataclass
from typing import Any, Optional

from internal.config import get_config

from .tools_common import api_request
from .us_congressional_districts import get_state_info

_OFFICES = frozenset({"senate", "governor", "house"})
_RACE_TYPES = frozenset(
    {"general", "special", "primary_d", "primary_r", "primary_open", "runoff"}
)
_ETAG_CACHE_MAX = 16
_ETAG_CACHE_MAX_BYTES = 8 * 1024 * 1024
_SNAPSHOT_CACHE_MAX = 128
_SNAPSHOT_CACHE_MAX_BYTES = 16 * 1024 * 1024
_SNAPSHOT_TTL_SECONDS = 300.0
_DEFAULT_STATE_PAGE = 10
_MAX_PROJECTED_BYTES = 2 * 1024 * 1024

_CATEGORIES_TITLE = "Prediction Market Categories"
_CATEGORY_HEADERS = ["Name", "Path", "Parent Path", "Depth"]
_MAP_HEADERS = [
    "State", "Office", "District", "Race", "Event ID", "Candidate",
    "Party", "YES Price", "24h Change", "Leader", "Status",
]
_MAP_WARNING = (
    "Election-map prices may trail the live feed; a market leader is not an "
    "election winner."
)


@dataclass
class _EtagEntry:
    etag: str
    data: Optional[dict[str, Any]]
    body_bytes: int


@dataclass
class _SnapshotPage:
    expires_at: float
    cache_key: tuple[Any, ...]
    data: dict[str, Any]
    offset: int
    page_size: int
    etag: Optional[str]
    body_bytes: int


_etag_cache: OrderedDict[tuple[Any, ...], _EtagEntry] = OrderedDict()
_snapshot_pages: OrderedDict[str, _SnapshotPage] = OrderedDict()
_cache_lock = asyncio.Lock()


def _envelope_payload(response: Any) -> dict[str, Any]:
    """Raise on an HTTP error, then return the ``data`` object of the envelope."""
    response.raise_for_status()
    body = response.json()
    data = body.get("data") if isinstance(body, dict) else None
    if not isinstance(data, dict):
        raise RuntimeError("The upstream response did not include a data object.")
    return data


def _csv_filter(value: Optional[str], allowed: frozenset[str], name: str) -> Optional[str]:
    if not value or not value.strip():
        return None
    values = [part.strip().lower() for part in value.split(",") if part.strip()]
    invalid = [part for part in values if part not in allowed]
    if not values or invalid:
        raise ValueError(f"{name} must contain only: {', '.join(sorted(allowed))}.")
    return ",".join(dict.fromkeys(values))


def _state_code(value: Optional[str]) -> Optional[str]:
    if not value or not value.strip():
        return None
    cleaned = value.strip()
    if cleaned.upper() == "DC" or cleaned.casefold() == "district of columbia":
        raise ValueError("DC is not included in the election map.")
    info = get_state_info(cleaned)
    if not info:
        raise ValueError(
            "state must be a two-letter code or full name of one of the 50 states."
        )
    return str(info["state_code"])


def _valid_category_tree(nodes: Any) -> bool:
    if not isinstance(nodes, list):
        return False
    for node in nodes:
        if not isinstance(node, dict):
            return False
        if not isinstance(node.get("name"), str) or not isinstance(node.get("path"), str):
            return False
        children = node.get("children")
        if children is not None and not _valid_category_tree(children):
            return False
    return True


def _flatten_categories(
    nodes: Any, parent_path: Optional[str] = None, depth: int = 0
) -> list[list[Any]]:
    rows: list[list[Any]] = []
    if not isinstance(nodes, list):
        return rows
    for node in nodes:
        if not isinstance(node, dict):
            continue
        path = node.get("path")
        rows.append([node.get("name"), path, parent_path, depth])
        rows.extend(_flatten_categories(node.get("children"), path, depth + 1))
    return rows


def _table(title: str, headers: list[str], rows: list[list[Any]]) -> dict[str, Any]:
    return {"type": "table", "title": title, "data": {"headers": headers, "rows": rows}}


async def list_prediction_categories_impl() -> dict[str, Any]:
    """Return the category tree as viz-json (table + root fields)."""
    response = await api_request("GET", "/v1/predictions/categories")
    data = _envelope_payload(response)
    categories = data.get("categories")
    if not _valid_category_tree(categories):
        raise RuntimeError("The category response did not contain a category tree.")
    rows = _flatten_categories(categories)
    return {
        "data": {"categories": categories},
        "table": _table(_CATEGORIES_TITLE, _CATEGORY_HEADERS, rows),
        "chartHints": None,
        "pagination": {"shown": len(rows), "total": len(rows), "next_cursor": None},
    }


def _map_rows(states: list[dict[str, Any]]) -> list[list[Any]]:
    rows: list[list[Any]] = []
    for state in states:
        state_label = state.get("code") or state.get("name")
        for office in ("senate", "governor", "house"):
            races = state.get(office)
            if not isinstance(races, list):
                continue
            for race in races:
                if not isinstance(race, dict):
                    continue
                leader_value = race.get("leader")
                leader: dict[str, Any] = leader_value if isinstance(leader_value, dict) else {}
                for outcome in race.get("outcomes") or []:
                    if not isinstance(outcome, dict):
                        continue
                    rows.append(
                        [
                            state_label,
                            office.title(),
                            race.get("district"),
                            race.get("raceType"),
                            race.get("eventId"),
                            outcome.get("name"),
                            outcome.get("party"),
                            outcome.get("yesPrice"),
                            outcome.get("yesPriceChange24h"),
                            (
                                outcome.get("symbol") == leader.get("symbol")
                                if leader
                                else None
                            ),
                            race.get("status"),
                        ]
                    )
    return rows


def _check_map_shape(data: dict[str, Any]) -> None:
    states = data.get("states")
    if not isinstance(states, list) or not all(
        isinstance(item, dict) and isinstance(item.get("code"), str) for item in states
    ):
        raise RuntimeError("The election map did not contain a states array.")


async def _fetch_map(
    cache_key: tuple[Any, ...], path: str, params: dict[str, Any]
) -> tuple[dict[str, Any], bool, Optional[str]]:
    async with _cache_lock:
        cached = _etag_cache.get(cache_key)
        if cached:
            _etag_cache.move_to_end(cache_key)
    headers = {"Accept-Encoding": "gzip"}
    if cached and cached.etag:
        headers["If-None-Match"] = cached.etag
    response = await api_request("GET", path, params=params or None, headers=headers)
    # Check 304 before raise_for_status: httpx treats 3xx as an error there.
    if response.status_code == 304:
        if cached and cached.data is not None:
            return cached.data, True, cached.etag
        # A conditional response without its body is unusable. Recover with
        # the required unconditional read rather than fabricating an empty map.
        response = await api_request(
            "GET", path, params=params or None, headers={"Accept-Encoding": "gzip"}
        )
    data = _envelope_payload(response)
    _check_map_shape(data)
    etag = response.headers.get("ETag")
    cache_control = response.headers.get("Cache-Control", "").lower()
    body_bytes = len(response.content)
    async with _cache_lock:
        if etag and "no-store" not in cache_control and body_bytes <= _ETAG_CACHE_MAX_BYTES:
            _etag_cache[cache_key] = _EtagEntry(etag=etag, data=data, body_bytes=body_bytes)
            _etag_cache.move_to_end(cache_key)
            while (
                len(_etag_cache) > _ETAG_CACHE_MAX
                or sum(entry.body_bytes for entry in _etag_cache.values())
                > _ETAG_CACHE_MAX_BYTES
            ):
                _etag_cache.popitem(last=False)
        else:
            _etag_cache.pop(cache_key, None)
    return data, False, etag


async def _snapshot_from_cursor(cursor: str, cache_key: tuple[Any, ...]) -> _SnapshotPage:
    now = time.monotonic()
    async with _cache_lock:
        expired = [token for token, page in _snapshot_pages.items() if page.expires_at <= now]
        for token in expired:
            _snapshot_pages.pop(token, None)
        page = _snapshot_pages.get(cursor)
        if page is not None:
            _snapshot_pages.move_to_end(cursor)
    if page is None or page.cache_key != cache_key:
        raise ValueError(
            "This election-map cursor is stale or invalid; restart without a cursor."
        )
    return page


async def _next_cursor(page: _SnapshotPage) -> str:
    token = secrets.token_urlsafe(24)
    async with _cache_lock:
        _snapshot_pages[token] = page
        _snapshot_pages.move_to_end(token)
        while (
            len(_snapshot_pages) > _SNAPSHOT_CACHE_MAX
            or sum(
                {id(item.data): item.body_bytes for item in _snapshot_pages.values()}.values()
            ) > _SNAPSHOT_CACHE_MAX_BYTES
        ):
            _snapshot_pages.popitem(last=False)
    return token


def _json_bytes(value: Any) -> int:
    return len(json.dumps(value, separators=(",", ":"), ensure_ascii=False).encode("utf-8"))


async def get_prediction_election_map_impl(
    cycle: int = 2026,
    state: Optional[str] = None,
    office: Optional[str] = None,
    race_type: Optional[str] = None,
    include_resolved: bool = True,
    include_non_front_runners: bool = False,
    limit: Optional[int] = None,
    cursor: Optional[str] = None,
) -> dict[str, Any]:
    """Return one page of the election map as viz-json (table + root fields)."""
    if isinstance(cycle, bool) or not isinstance(cycle, int):
        raise ValueError("cycle must be an integer election year.")
    state_code = _state_code(state)
    office_csv = _csv_filter(office, _OFFICES, "office")
    race_csv = _csv_filter(race_type, _RACE_TYPES, "race_type")
    if limit is not None and (isinstance(limit, bool) or limit < 1 or limit > 50):
        raise ValueError("limit must be between 1 and 50 states.")

    params: dict[str, Any] = {
        "includeResolved": include_resolved,
        "includeNonFrontRunners": include_non_front_runners,
    }
    if state_code:
        params["state"] = state_code
    if office_csv:
        params["office"] = office_csv
    if race_csv:
        params["raceType"] = race_csv
    environment = get_config().finance_api.base_url.rstrip("/")
    cache_key = (
        environment, cycle, state_code, office_csv, race_csv,
        include_resolved, include_non_front_runners,
    )
    page_size = 1 if state_code else (limit or _DEFAULT_STATE_PAGE)
    revalidated = False
    etag: Optional[str] = None
    if cursor:
        snapshot = await _snapshot_from_cursor(cursor, cache_key)
        data, offset, page_size = snapshot.data, snapshot.offset, snapshot.page_size
        etag = snapshot.etag
    else:
        data, revalidated, etag = await _fetch_map(
            cache_key, f"/v1/predictions/elections/{cycle}/states", params
        )
        offset = 0

    states = data["states"]
    if state_code:
        matching_states = [item for item in states if item.get("code") == state_code]
        if len(matching_states) != 1:
            raise RuntimeError(
                "The state-filtered election map did not return exactly the requested state."
            )
        result_states = matching_states
    else:
        result_states = states
    states_page = result_states if state_code else result_states[offset : offset + page_size]
    next_offset = offset + len(states_page)
    next_cursor = None
    projected = {
        "cycle": data.get("cycle"),
        "electionDate": data.get("electionDate"),
        "asOf": data.get("asOf"),
        "national": data.get("national"),
        "states": states_page,
    }
    projected_bytes = _json_bytes(projected)
    if projected_bytes > _MAX_PROJECTED_BYTES:
        raise ValueError(
            "One whole-state election-map page exceeds the response budget "
            f"({projected_bytes} > {_MAX_PROJECTED_BYTES} bytes); narrow office or race_type."
        )
    if next_offset < len(result_states):
        snapshot_bytes = _json_bytes(data)
        if snapshot_bytes > _SNAPSHOT_CACHE_MAX_BYTES:
            raise ValueError(
                "The election-map snapshot exceeds the local cursor budget "
                f"({snapshot_bytes} > {_SNAPSHOT_CACHE_MAX_BYTES} bytes); narrow the filters."
            )
        next_cursor = await _next_cursor(
            _SnapshotPage(
                expires_at=time.monotonic() + _SNAPSHOT_TTL_SECONDS,
                cache_key=cache_key,
                data=data,
                offset=next_offset,
                page_size=page_size,
                etag=etag,
                body_bytes=snapshot_bytes,
            )
        )
    result = {
        "data": projected,
        "table": _table(
            f"{cycle} Prediction Election Map", _MAP_HEADERS, _map_rows(states_page)
        ),
        "chartHints": None,
        "pagination": {
            "shown": len(states_page),
            "total": len(result_states),
            "offset": offset,
            "next_cursor": next_cursor,
            "snapshot_pinned": True,
        },
        "metadata": {
            "etag": etag,
            "etag_revalidated": revalidated,
            "source": (
                "pinned_cursor" if cursor else ("etag_304" if revalidated else "upstream_200")
            ),
            "as_of": data.get("asOf"),
        },
        "warnings": [_MAP_WARNING],
    }
    final_bytes = _json_bytes(result)
    if final_bytes > _MAX_PROJECTED_BYTES:
        if next_cursor:
            async with _cache_lock:
                _snapshot_pages.pop(next_cursor, None)
        raise ValueError(
            "One whole-state election-map page exceeds the response budget "
            f"({final_bytes} > {_MAX_PROJECTED_BYTES} bytes); narrow office or race_type."
        )
    return result


def _clear_reference_caches_for_tests() -> None:
    """Reset process-local caches for isolated unit tests."""
    _etag_cache.clear()
    _snapshot_pages.clear()
