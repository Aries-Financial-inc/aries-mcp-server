"""Screener tag validation helpers.

Provides utilities for validating screener tags against the Finance.dev API.
Loads tag definitions, builds screener requests per tag, and runs concurrent
validation checks with retry logic.
"""

from __future__ import annotations

import asyncio
import json
import random
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import httpx

RETRY_STATUS_CODES = {429, 500, 502, 503, 504}


@dataclass
class TagRow:
    tag: str
    units: str
    file_name: str


def map_operator_and_value(units: str) -> Tuple[str, str]:
    """Map units text to a deterministic operator/value pair."""
    units_l = units.lower()
    if "string" in units_l or "text" in units_l:
        return "contains", "a"
    if "date" in units_l:
        return "eq", "2024-01-01"
    if "time" in units_l:
        return "contains", "12"
    return "gte", "0"


def response_is_working(payload: Any) -> bool:
    """Return True when response has no top-level error key."""
    if isinstance(payload, dict) and "error" in payload:
        return False
    return True


def resolve_selected_files(
    category_files: Dict[str, str],
    category_filters: Optional[Sequence[str]],
) -> List[Tuple[str, str]]:
    """Resolve category filters into ordered (category, filename) pairs."""
    ordered_items = list(category_files.items())
    if not category_filters:
        return ordered_items

    selected: list[Tuple[str, str]] = []
    for raw_filter in category_filters:
        needle = raw_filter.strip().lower()
        matched = [
            (category, filename)
            for category, filename in ordered_items
            if needle in {category.lower(), filename.lower()}
        ]
        if not matched:
            raise ValueError(
                f"Unknown --category value '{raw_filter}'. "
                f"Use one of categories: {', '.join(category_files.keys())} "
                f"or file names: {', '.join(category_files.values())}"
            )
        for item in matched:
            if item not in selected:
                selected.append(item)
    return selected


def load_tag_rows(
    tags_dir: Path,
    category_files: Dict[str, str],
    category_filters: Optional[Sequence[str]] = None,
) -> List[TagRow]:
    """Load all tag rows in configured order, preserving duplicates."""
    rows: list[TagRow] = []
    for _category, file_name in resolve_selected_files(category_files, category_filters):
        path = tags_dir / file_name
        with path.open(encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, list):
            raise ValueError(f"Tag file {path} must contain a JSON array")
        for item in data:
            if not isinstance(item, dict):
                raise ValueError(f"Tag entry in {path} must be an object")
            tag = str(item.get("tag", "")).strip()
            units = str(item.get("units", "")).strip()
            if not tag:
                raise ValueError(f"Tag entry in {path} missing non-empty 'tag'")
            rows.append(TagRow(tag=tag, units=units, file_name=file_name))
    return rows


def duplicate_flags(rows: Sequence[TagRow]) -> Dict[str, bool]:
    """Return global duplicate flags by tag name."""
    counts = Counter(row.tag for row in rows)
    return {tag: count > 1 for tag, count in counts.items()}


def build_request(row: TagRow) -> Tuple[Dict[str, Any], Dict[str, str]]:
    """Create screener body and params for a single tag row."""
    operator, value = map_operator_and_value(row.units)
    body = {
        "operator": "AND",
        "clauses": [
            {
                "field": row.tag,
                "operator": operator,
                "value": value,
            }
        ],
    }
    params = {
        "page_size": "1",
        "primary_only": "true",
    }
    return body, params


def _is_retryable_response(response: httpx.Response) -> bool:
    return response.status_code in RETRY_STATUS_CODES


def _is_retryable_exception(exc: Exception) -> bool:
    return isinstance(exc, (httpx.TimeoutException, httpx.TransportError))


async def check_tag(
    client: httpx.AsyncClient,
    url: str,
    headers: Dict[str, str],
    row: TagRow,
    max_retries: int,
) -> Dict[str, Any]:
    """Call screener API for one tag and return status + diagnostics."""
    body, params = build_request(row)

    attempt = 0
    while True:
        try:
            response = await client.post(url, headers=headers, json=body, params=params)
            if _is_retryable_response(response) and attempt < max_retries:
                delay = (0.5 * (2**attempt)) + random.uniform(0, 0.2)
                await asyncio.sleep(delay)
                attempt += 1
                continue

            try:
                payload = response.json()
            except Exception:
                payload = {
                    "error": f"non-json-response status={response.status_code} "
                    f"body={response.text[:300]}"
                }

            working = response.is_success and response_is_working(payload)
            error_message = ""
            if not working:
                if not response.is_success:
                    error_message = (
                        f"HTTP {response.status_code}: {response.text[:300]}"
                    )
                elif isinstance(payload, dict):
                    raw_error = payload.get("error", payload)
                    if isinstance(raw_error, dict):
                        error_message = json.dumps(raw_error)
                    else:
                        error_message = str(raw_error)
                else:
                    error_message = str(payload)

            return {
                "working": working,
                "status_code": response.status_code,
                "error": error_message,
            }
        except Exception as exc:
            if _is_retryable_exception(exc) and attempt < max_retries:
                delay = (0.5 * (2**attempt)) + random.uniform(0, 0.2)
                await asyncio.sleep(delay)
                attempt += 1
                continue
            return {
                "working": False,
                "status_code": None,
                "error": str(exc),
            }


async def run_checks(
    rows: Sequence[TagRow],
    screener_url: str,
    bearer_token: str,
    account_id: Optional[str],
    workers: int,
    timeout: float,
    max_retries: int,
) -> List[Dict[str, Any]]:
    """Run tag checks concurrently and preserve input order in output."""
    dup_map = duplicate_flags(rows)
    results: list[Optional[Dict[str, Any]]] = [None] * len(rows)

    headers: Dict[str, str] = {
        "Authorization": f"Bearer {bearer_token}",
        "Content-Type": "application/json",
    }
    if account_id:
        headers["X-Account-ID"] = account_id

    semaphore = asyncio.Semaphore(max(1, workers))
    url = screener_url

    limits = httpx.Limits(
        max_connections=max(1, workers),
        max_keepalive_connections=max(1, workers),
    )
    client_timeout = httpx.Timeout(timeout)

    async with httpx.AsyncClient(limits=limits, timeout=client_timeout) as client:

        async def _worker(index: int, row: TagRow) -> None:
            async with semaphore:
                outcome = await check_tag(
                    client=client,
                    url=url,
                    headers=headers,
                    row=row,
                    max_retries=max_retries,
                )
                results[index] = {
                    "tag": row.tag,
                    "working": outcome["working"],
                    "duplicate": dup_map[row.tag],
                    "file_name": row.file_name,
                    "status_code": outcome["status_code"],
                    "error": outcome["error"],
                }

        await asyncio.gather(*[_worker(i, row) for i, row in enumerate(rows)])

    return [r for r in results if r is not None]
