"""MongoDB-backed pagination cache for large API responses.

Stores full datasets in a ``pagination_cache`` collection and serves
individual pages via MongoDB ``$slice`` projection so only the requested
page travels over the wire.

Documents have the shape::

    {
        "_id": "<session>:<tool>:<symbol>",
        "data": [ ...full dataset... ],
        "total": 10001,
        "created_at": datetime           # TTL index auto-deletes after 30 min
    }

All public helpers swallow exceptions and log warnings so that a MongoDB
outage never breaks the tool — callers simply fall back to a fresh API call.
"""

import math
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from internal.infra.observability import get_logger

logger = get_logger(__name__)

_COLLECTION_NAME = "pagination_cache"


def make_cache_key(session_id: str, *parts: str) -> str:
    """Build a cache key like ``"session123:unusual_options:SPX"``."""
    return ":".join([session_id, *parts])


async def put(pool: Any, key: str, data: List[Dict[str, Any]]) -> None:
    """Store the full dataset under *key* (upsert)."""
    try:
        async with pool.acquire() as db:
            col = db[_COLLECTION_NAME]
            await col.update_one(
                {"_id": key},
                {
                    "$set": {
                        "data": data,
                        "total": len(data),
                        "created_at": datetime.now(timezone.utc),
                    }
                },
                upsert=True,
            )
            logger.debug(
                "pagination_cache.put",
                key=key,
                total=len(data),
            )
    except Exception as exc:
        logger.warning("pagination_cache.put failed", key=key, error=str(exc))


async def get_page(
    pool: Any,
    key: str,
    page: int,
    page_size: int,
) -> Optional[Dict[str, Any]]:
    """Return a single page from the cached dataset using ``$slice``.

    Returns ``None`` on cache miss or error.  On hit returns::

        {"data": [...page items...], "total": <int>}
    """
    try:
        skip = (page - 1) * page_size
        async with pool.acquire() as db:
            col = db[_COLLECTION_NAME]
            doc = await col.find_one(
                {"_id": key},
                projection={"data": {"$slice": [skip, page_size]}, "total": 1},
            )
        if doc is None:
            return None
        return {"data": doc.get("data", []), "total": doc.get("total", 0)}
    except Exception as exc:
        logger.warning("pagination_cache.get_page failed", key=key, error=str(exc))
        return None


async def get_page_clamped(
    pool: Any,
    key: str,
    page: int,
    page_size: int,
) -> Optional[Dict[str, Any]]:
    """Return a single page from the cached dataset, clamping to the last
    valid page when *page* exceeds the total number of pages.

    Returns ``None`` on cache miss or error.  On hit returns::

        {"data": [...page items...], "total": <int>, "page": <int>}

    The returned ``page`` may differ from the requested one if it was clamped.
    """
    cached = await get_page(pool, key, page, page_size)
    if cached is None:
        return None
    total = cached["total"]
    max_page = max(1, math.ceil(total / page_size)) if total else 1
    if page > max_page:
        page = max_page
        cached = await get_page(pool, key, page, page_size)
        if cached is None:
            return None
    cached["page"] = page
    return cached


def clamp_page_slice(
    items: List[Dict[str, Any]],
    page: int,
    page_size: int,
) -> Tuple[List[Dict[str, Any]], int, int]:
    """Clamp *page* to the valid range and return the slice.

    Returns ``(page_data, clamped_page, total)``.
    """
    total = len(items)
    if total:
        max_page = max(1, math.ceil(total / page_size))
        page = min(page, max_page)
    start = (page - 1) * page_size
    return items[start : start + page_size], page, total


async def invalidate(pool: Any, key: str) -> None:
    """Delete a single cache entry."""
    try:
        async with pool.acquire() as db:
            col = db[_COLLECTION_NAME]
            await col.delete_one({"_id": key})
    except Exception as exc:
        logger.warning("pagination_cache.invalidate failed", key=key, error=str(exc))
