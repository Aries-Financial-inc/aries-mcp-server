"""MongoDB-backed cache for client-side pagination of large API responses.

Some backend APIs (e.g. unusual options activity) do not support server-side
pagination and return the full dataset on every call.  This module caches the
raw response in MongoDB keyed by symbol so that:

* The first request fetches from the API and stores the result.
* Subsequent page requests (from any user) are served from cache.
* Each entry auto-expires via a MongoDB TTL index (5 min).
* Works across multiple service instances (shared MongoDB).
"""

import asyncio
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable, Dict, List, Optional

from internal.infra.finance_api.http_context import (
    get_tool_provenance,
    record_cache_provenance,
    record_cached_completeness,
)
from internal.infra.observability import get_logger

logger = get_logger(__name__)

# Collection name for pagination cache documents
COLLECTION_NAME = "pagination_cache"

# TTL in seconds — must match the TTL index created in MongoDBPool.initialize()
DEFAULT_TTL_SECONDS = 300  # 5 minutes

# A successful EMPTY result is a real answer and is now cached, but for much
# less time than a populated one: "no matches" flips back as soon as the market
# or the filter does. Enforced in-document (``ttl_seconds``) because the Mongo
# TTL index is a single ``expireAfterSeconds`` on ``created_at`` and cannot
# carry two budgets; the index still garbage-collects the row at 300s.
NEGATIVE_TTL_SECONDS = 30

# Upper bound on how long a caller waits for another caller's in-flight fetch
# before giving up and fetching for itself. Bounded so a wedged upstream call
# cannot pile every concurrent caller behind it.
SINGLEFLIGHT_WAIT_SECONDS = 30.0

# Per-key singleflight registry. IN-PROCESS ONLY: it collapses the stampede
# inside one worker, which is where the concurrent MCP fan-out happens. With N
# replicas the worst case is N concurrent upstream fetches instead of one —
# a distributed lock (Mongo findAndModify lease / Redis) would be needed to
# close that, and is deliberately NOT built here.
_inflight: Dict[str, "asyncio.Future"] = {}

# Type aliases for callbacks used by paginated_fetch
FetchFn = Callable[[], Awaitable[List[Any]]]
FilterFn = Callable[[List[Any]], List[Any]]
PostCacheFn = Callable[[str, List[Any], "PaginationCache"], Awaitable[None]]

# cache_status values carried back to callers.
CACHE_HIT = "hit"                # served from a populated cache entry
CACHE_EMPTY_HIT = "empty_hit"    # served from a cached SUCCESSFUL empty result
CACHE_MISS = "miss"              # fetched upstream during this call
CACHE_COALESCED = "coalesced"    # waited on another caller's in-flight fetch


class CachedPage(tuple):
    """``(data, total)`` — plus where it came from and when.

    A tuple subclass so every existing ``page, total = await get_page(...)``
    unpack keeps working; the provenance rides along as attributes.
    """

    def __new__(cls, data: List[Any], total: int, *, cache_status: str,
                fetched_at: Optional[datetime], completeness: Optional[dict] = None):
        obj = super().__new__(cls, (data, total))
        obj.cache_status = cache_status
        obj.fetched_at = fetched_at
        obj.completeness = completeness
        return obj

    @property
    def data(self) -> List[Any]:
        return self[0]

    @property
    def total(self) -> int:
        return self[1]


class PaginatedResult(tuple):
    """``(page_data, total, page)`` — plus ``cache_status`` / ``fetched_at``.

    Same trick as :class:`CachedPage`: the 3-tuple contract is unchanged, so
    callers that do not care about provenance need no edit.
    """

    def __new__(cls, page_data: List[Any], total: int, page: int, *,
                cache_status: str, fetched_at: Optional[datetime]):
        obj = super().__new__(cls, (page_data, total, page))
        obj.cache_status = cache_status
        obj.fetched_at = fetched_at
        return obj


def _as_utc(value: Any) -> Optional[datetime]:
    """Coerce a stored timestamp to an aware UTC datetime, or None."""
    if not isinstance(value, datetime):
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


class PaginationCache:
    """MongoDB-backed cache with TTL for paginated data.

    Document schema:
        {
            "_id":         "<cache_key>",
            "data":        [ ... ],          # full dataset (may be empty)
            "total":       int,              # len(data) — avoids re-counting
            "created_at":  datetime (UTC),   # TTL index expires on this
            "ttl_seconds": int,              # logical TTL, checked on read
            "fetched_at": datetime (UTC),   # original retrieval/capture time
            "completeness": dict or null,   # retained page-cap evidence
        }
    """

    def __init__(self, *, fetched_at: Optional[datetime] = None,
                 completeness: Optional[dict] = None):
        # A handle bound to one retrieval preserves evidence when a callback
        # writes derived date-group subsets. The normal singleton has no defaults.
        self._snapshot_fetched_at = fetched_at
        self._snapshot_completeness = completeness

    def _collection(self):
        """Lazily get the pagination_cache collection from the MongoDB pool."""
        # Public adaptation: the public Mongo layer exposes ``get_mongo_pool()``
        # (None until connect_mongo() runs) and ``MongoDBPool.database``.
        from internal.infra.mongo import get_mongo_pool

        pool = get_mongo_pool()
        if pool is None:
            raise RuntimeError("MongoDB pool not initialized.")
        return pool.database[COLLECTION_NAME]

    # -- public API -----------------------------------------------------------

    async def get_page(
        self,
        key: str,
        page: int,
        page_size: int,
    ) -> Optional[CachedPage]:
        """Return a :class:`CachedPage` or None on cache miss.

        The result unpacks as ``(page_slice, total_count)`` exactly as before;
        ``cache_status`` and ``fetched_at`` are attributes on it, so a caller
        can explain a five-minute-old number instead of presenting it as fresh.

        Uses MongoDB's $slice projection to fetch only the requested page,
        avoiding pulling the full dataset over the wire. Pages are 1-indexed.
        An entry whose logical ``ttl_seconds`` has passed is reported as a miss
        even though the Mongo TTL index has not collected it yet.
        """
        try:
            col = self._collection()
            start = (page - 1) * page_size

            doc = await col.find_one(
                {"_id": key},
                {
                    "total": 1,
                    "created_at": 1,
                    "fetched_at": 1,
                    "completeness": 1,
                    "ttl_seconds": 1,
                    "data": {"$slice": [start, page_size]},
                },
            )
            if doc is None:
                return None

            created_at = _as_utc(doc.get("created_at"))
            fetched_at = _as_utc(doc.get("fetched_at")) or created_at
            ttl = doc.get("ttl_seconds") or DEFAULT_TTL_SECONDS
            if fetched_at is None:
                return None  # no age evidence: do not serve an unbounded cache hit
            ttl_origin = min(fetched_at, created_at) if created_at else fetched_at
            age = (datetime.now(timezone.utc) - ttl_origin).total_seconds()
            if age > ttl:
                return None

            total = doc.get("total", 0)
            return CachedPage(
                doc.get("data", []),
                total,
                cache_status=CACHE_EMPTY_HIT if total == 0 else CACHE_HIT,
                fetched_at=fetched_at,
                completeness=doc.get("completeness"),
            )
        except Exception:
            logger.warning("pagination_cache: get_page failed", exc_info=True)
            return None

    async def put(
        self,
        key: str,
        data: List[Any],
        ttl_seconds: int = DEFAULT_TTL_SECONDS,
        *,
        fetched_at: Optional[datetime] = None,
        completeness: Optional[dict] = None,
    ) -> Optional[datetime]:
        """Store *data* under *key*.  Overwrites any existing entry.

        Returns the stored ``created_at`` so the caller can report provenance,
        or None when the write failed (the cache is best-effort).

        An empty *data* is a legitimate entry — a SUCCESSFUL "no rows" answer,
        stored with the shorter ``NEGATIVE_TTL_SECONDS``. A failed fetch must
        never reach here: the exception propagates instead.
        """
        created_at = datetime.now(timezone.utc)
        fetched_at = _as_utc(fetched_at) or self._snapshot_fetched_at or created_at
        completeness = completeness or self._snapshot_completeness
        try:
            col = self._collection()
            await col.replace_one(
                {"_id": key},
                {
                    "_id": key,
                    "data": data,
                    "total": len(data),
                    "created_at": created_at,
                    "fetched_at": fetched_at,
                    "completeness": completeness,
                    "ttl_seconds": ttl_seconds,
                },
                upsert=True,
            )
            return fetched_at
        except Exception:
            logger.warning("pagination_cache: put failed", exc_info=True)
            return None

    async def invalidate(self, key: str) -> None:
        """Remove a specific cache entry."""
        try:
            col = self._collection()
            await col.delete_one({"_id": key})
        except Exception:
            logger.warning("pagination_cache: invalidate failed", exc_info=True)


def make_cache_key(*parts: str) -> str:
    """Build a cache key from arbitrary parts.

    Example:
        make_cache_key("unusual_options", "SPX")
        # → "unusual_options:SPX"
    """
    return ":".join(parts)


# Module-level singleton
pagination_cache = PaginationCache()


async def paginated_fetch(
    *,
    base_key: str,
    active_key: str,
    page: int,
    limit: int,
    fetch_fn: FetchFn,
    filter_fn: Optional[FilterFn] = None,
    post_cache_fn: Optional[PostCacheFn] = None,
) -> PaginatedResult:
    """Common pagination logic shared across all paginated tools.

    Args:
        base_key:      Cache key for the full (unfiltered) dataset.
        active_key:    Cache key for the current query (may equal base_key
                       when no filters are active).
        page:          1-indexed page number (already validated).
        limit:         Page size (already validated).
        fetch_fn:      Async callable that fetches the full dataset from the
                       upstream API and returns a flat list.
        filter_fn:     Optional sync callable that takes the full list and
                       returns a filtered subset.  Ignored when
                       ``active_key == base_key``.
        post_cache_fn: Optional async callable invoked after the full dataset
                       is cached (e.g. to pre-cache date-grouped subsets).
                       Receives (base_key, all_items, pagination_cache).

    Returns:
        A :class:`PaginatedResult` — unpacks as
        ``(page_data, total, clamped_page)`` and additionally carries
        ``cache_status`` and ``fetched_at``.

    Concurrent identical misses are collapsed into one upstream call (see
    ``_inflight``; in-process only). A fetch that RAISES is never written as an
    empty result — the exception propagates to every waiter.
    """
    # 1. Try cache
    cached = await pagination_cache.get_page(active_key, page, limit)
    if cached is not None:
        page_data, total = cached
        # If requested page is beyond available data, clamp to last page
        if not page_data and total > 0 and page > 1:
            total_pages = max(1, -(-total // limit))
            page = min(page, total_pages)
            reread = await pagination_cache.get_page(active_key, page, limit)
            if reread is not None:
                cached = reread
                page_data, total = reread
        record_cache_provenance(cached.cache_status, cached.fetched_at)
        record_cached_completeness(cached.completeness)
        return PaginatedResult(
            page_data, total, page,
            cache_status=cached.cache_status,
            fetched_at=cached.fetched_at,
        )

    # 2. Cache miss — fetch the full dataset once, however many callers asked.
    subset, fetched_at, cache_status = await _fetch_and_store(
        base_key=base_key,
        active_key=active_key,
        fetch_fn=fetch_fn,
        filter_fn=filter_fn,
        post_cache_fn=post_cache_fn,
    )

    # 3. Clamp page and slice
    total = len(subset)
    total_pages = max(1, -(-total // limit))
    if page > total_pages and total > 0:
        page = total_pages
    start = (page - 1) * limit
    page_data = subset[start : start + limit]

    record_cache_provenance(cache_status, fetched_at)
    return PaginatedResult(
        page_data, total, page,
        cache_status=cache_status,
        fetched_at=fetched_at,
    )


async def _fetch_and_store(
    *,
    base_key: str,
    active_key: str,
    fetch_fn: FetchFn,
    filter_fn: Optional[FilterFn],
    post_cache_fn: Optional[PostCacheFn],
):
    """Run (or join) the single upstream fetch for *base_key* and cache it.

    Returns ``(subset, fetched_at, cache_status)``. The first caller for a key
    becomes the leader and owns the upstream call; everyone else waits on its
    future for at most ``SINGLEFLIGHT_WAIT_SECONDS`` and then, rather than
    hanging, does the fetch itself.
    """
    leader_future = _inflight.get(base_key)
    if leader_future is not None:
        # No await between the get above and the awaits below, so no second
        # caller can slip in and become a second leader.
        try:
            all_items, fetched_at, completeness = await asyncio.wait_for(
                asyncio.shield(leader_future), SINGLEFLIGHT_WAIT_SECONDS
            )
        except asyncio.TimeoutError:
            logger.warning(
                "pagination_cache: singleflight wait expired, fetching directly",
                cache_key=base_key,
            )
        else:
            # The leader has already written the base key; re-derive our own
            # subset without touching the network. A follower whose filter
            # differs from the leader's still caches its own view.
            subset = _apply_filter(all_items, base_key, active_key, filter_fn)
            if filter_fn is not None and active_key != base_key:
                await pagination_cache.put(
                    active_key,
                    subset,
                    ttl_seconds=DEFAULT_TTL_SECONDS if subset else NEGATIVE_TTL_SECONDS,
                    fetched_at=fetched_at,
                    completeness=completeness,
                )
            record_cached_completeness(completeness)
            return subset, fetched_at, CACHE_COALESCED
        return await _do_fetch(base_key, active_key, fetch_fn, filter_fn,
                               post_cache_fn, future=None)

    future = asyncio.get_running_loop().create_future()
    _inflight[base_key] = future
    return await _do_fetch(base_key, active_key, fetch_fn, filter_fn,
                           post_cache_fn, future=future)


def _apply_filter(
    all_items: List[Any],
    base_key: str,
    active_key: str,
    filter_fn: Optional[FilterFn],
) -> List[Any]:
    if filter_fn is not None and active_key != base_key:
        return filter_fn(all_items) if all_items else []
    return all_items


def _fail_waiters(
    base_key: str, future: "Optional[asyncio.Future]", exc: BaseException
) -> None:
    """Release the singleflight slot and propagate *exc* to every waiter."""
    if future is None:
        return
    _inflight.pop(base_key, None)
    if not future.done():
        future.set_exception(exc)
        future.exception()  # mark retrieved; the leader re-raises


def _release_waiters(
    base_key: str, future: "Optional[asyncio.Future]", all_items: List[Any], fetched_at: datetime,
    completeness: Optional[dict],
) -> None:
    """Release the singleflight slot and hand *all_items* to every waiter."""
    if future is None:
        return
    _inflight.pop(base_key, None)
    if not future.done():
        future.set_result((all_items, fetched_at, completeness))


async def _do_fetch(
    base_key: str,
    active_key: str,
    fetch_fn: FetchFn,
    filter_fn: Optional[FilterFn],
    post_cache_fn: Optional[PostCacheFn],
    *,
    future: "Optional[asyncio.Future]",
):
    """Fetch upstream, write the cache, and hand the result to any waiters."""
    previous = get_tool_provenance()
    prior_datasets = len((previous.completeness or {}).get("datasets", [])) if previous else 0
    try:
        all_items = await fetch_fn()
    except BaseException as exc:
        # A failure is NOT an empty result: nothing is cached, and every waiter
        # sees the same exception rather than a fabricated "no data".
        _fail_waiters(base_key, future, exc)
        raise

    fetched_at = datetime.now(timezone.utc)
    current = get_tool_provenance()
    datasets = (current.completeness or {}).get("datasets", [])[prior_datasets:] if current else []
    completeness = {"truncated": True, "datasets": datasets} if datasets else None
    # Everything after a successful fetch is leader-owned cache work. The data
    # is valid whatever happens to it, so the waiters receive ``all_items`` on
    # EVERY exit — a failing cache write, a raising post_cache_fn/filter_fn, or
    # the leader being cancelled. Otherwise the future sat pending in
    # ``_inflight`` forever and every later miss waited the full singleflight
    # timeout on it before fetching for itself.
    try:
        # Store the full dataset under the base key. An empty list is a
        # successful "no rows" answer and IS cached, just for
        # NEGATIVE_TTL_SECONDS — it used to fall through uncached, so every
        # no-match call re-hit the Finance API.
        stored_at = await pagination_cache.put(
            base_key,
            all_items,
            ttl_seconds=DEFAULT_TTL_SECONDS if all_items else NEGATIVE_TTL_SECONDS,
            completeness=completeness,
        )
        if stored_at is not None:
            fetched_at = stored_at

        # Optional: pre-cache subsets (e.g. date groups)
        if all_items and post_cache_fn is not None:
            await post_cache_fn(base_key, all_items, PaginationCache(
                fetched_at=fetched_at, completeness=completeness,
            ))

        subset = _apply_filter(all_items, base_key, active_key, filter_fn)
        if filter_fn is not None and active_key != base_key:
            await pagination_cache.put(
                active_key,
                subset,
                ttl_seconds=DEFAULT_TTL_SECONDS if subset else NEGATIVE_TTL_SECONDS,
                fetched_at=fetched_at,
                completeness=completeness,
            )
    finally:
        _release_waiters(base_key, future, all_items, fetched_at, completeness)

    return subset, fetched_at, CACHE_MISS
