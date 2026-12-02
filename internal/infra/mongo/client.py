"""MongoDB connection pool singleton for tool-call audit logging.

Two-layer pooling design:
  Layer 1 (TCP):  pymongo AsyncMongoClient with minPoolSize/maxPoolSize
  Layer 2 (App):  asyncio.Semaphore for app-level concurrency control

The application semaphore scales automatically:
  - Up   at >=80% utilisation  (factor 1.5x, capped at max_concurrent_scale)
  - Down at <=30% utilisation  (factor 0.75x, floored at max_concurrent_operations)
    performed in a background task so the hot path is never blocked.

If MONGODB_URI is not configured, connect_mongo() is a no-op and the pool
stays None; tracker functions check for this and skip silently.

Connectivity checks, retries and the restart-on-unreachable policy live in
watchdog.py, not here.
"""

import asyncio
from contextlib import asynccontextmanager
from typing import AsyncIterator, Optional

from pymongo import AsyncMongoClient, ASCENDING, DESCENDING

from internal.config import get_config
from internal.infra.observability import get_logger
from internal.infra.observability.metrics import (
    MONGO_POOL_ACTIVE,
    MONGO_POOL_CURRENT_LIMIT,
    MONGO_POOL_UTILIZATION,
    MONGO_SEMAPHORE_SCALE_TOTAL,
)

logger = get_logger(__name__)

# ---------------------------------------------------------------------------
# Indexes
# ---------------------------------------------------------------------------

_SINGLE_FIELD_INDEXES = [
    "request_id",
    "trace_id",
    "tool_name",
    "backend_id",
    "chat_id",
    "status",
    "started_at",
]

_COMPOUND_INDEXES = [
    [("tool_name", ASCENDING), ("started_at", DESCENDING)],
    [("backend_id", ASCENDING), ("started_at", DESCENDING)],
]


# ---------------------------------------------------------------------------
# Pool
# ---------------------------------------------------------------------------

class MongoDBPool:
    """Singleton MongoDB connection pool with two-layer concurrency control."""

    def __init__(
        self,
        client: AsyncMongoClient,
        database_name: str,
        collection_name: str,
        max_concurrent_operations: int,
        max_concurrent_scale: int,
    ) -> None:
        self._client = client
        self._database_name = database_name
        self._collection_name = collection_name
        self._max_concurrent_operations = max_concurrent_operations
        self._max_concurrent_scale = max_concurrent_scale

        self._semaphore = asyncio.Semaphore(max_concurrent_operations)
        self._current_limit = max_concurrent_operations
        self._active = 0
        self._lock = asyncio.Lock()

    @property
    def client(self) -> AsyncMongoClient:
        return self._client

    @property
    def database(self):
        return self._client[self._database_name]

    @property
    def collection(self):
        return self.database[self._collection_name]

    @asynccontextmanager
    async def acquire(self) -> AsyncIterator:
        """Async context manager that acquires a semaphore slot and yields the database."""
        async with self._semaphore:
            async with self._lock:
                self._active += 1
                utilization = self._active / self._current_limit
                MONGO_POOL_ACTIVE.set(self._active)
                MONGO_POOL_UTILIZATION.set(utilization)
                if utilization >= 0.8:
                    asyncio.create_task(self._scale_up())

            try:
                yield self.database
            finally:
                async with self._lock:
                    self._active -= 1
                    utilization = self._active / self._current_limit
                    MONGO_POOL_ACTIVE.set(self._active)
                    MONGO_POOL_UTILIZATION.set(utilization)
                    if utilization <= 0.3 and self._current_limit > self._max_concurrent_operations:
                        asyncio.create_task(self._scale_down())

    async def _scale_up(self) -> None:
        async with self._lock:
            new_limit = min(
                int(self._current_limit * 1.5),
                self._max_concurrent_scale,
            )
            if new_limit > self._current_limit:
                additional = new_limit - self._current_limit
                for _ in range(additional):
                    self._semaphore._value += 1  # type: ignore[attr-defined]
                self._current_limit = new_limit
                MONGO_POOL_CURRENT_LIMIT.set(new_limit)
                MONGO_SEMAPHORE_SCALE_TOTAL.labels(direction="up").inc()
                logger.info(
                    "MongoDB semaphore scaled up",
                    new_limit=new_limit,
                )

    async def _scale_down(self) -> None:
        async with self._lock:
            new_limit = max(
                int(self._current_limit * 0.75),
                self._max_concurrent_operations,
            )
            if new_limit < self._current_limit:
                reduce_by = self._current_limit - new_limit
                for _ in range(reduce_by):
                    if self._semaphore._value > 0:  # type: ignore[attr-defined]
                        self._semaphore._value -= 1  # type: ignore[attr-defined]
                self._current_limit = new_limit
                MONGO_POOL_CURRENT_LIMIT.set(new_limit)
                MONGO_SEMAPHORE_SCALE_TOTAL.labels(direction="down").inc()
                logger.info(
                    "MongoDB semaphore scaled down",
                    new_limit=new_limit,
                )

    async def close(self) -> None:
        await self._client.aclose()


# ---------------------------------------------------------------------------
# Singleton state
# ---------------------------------------------------------------------------

_pool: Optional[MongoDBPool] = None
_indexes_ensured = False


def get_mongo_pool() -> Optional[MongoDBPool]:
    """Return the active MongoDBPool, or None if not initialised."""
    return _pool


# ---------------------------------------------------------------------------
# Lifecycle
# ---------------------------------------------------------------------------

async def connect_mongo() -> None:
    """Create the audit MongoDB client and pool.

    Connectivity is not verified here: the startup gate in ``watchdog.py`` pings
    with retries (and restarts the pod if MongoDB stays unreachable), then calls
    ``ensure_indexes()``. The pool is kept even while MongoDB is unreachable --
    pymongo reconnects on its own once a primary is available.

    Safe to call even when MONGODB_URI is not configured -- it logs a warning
    and returns without error so the rest of the server starts normally.
    """
    global _pool, _indexes_ensured

    config = get_config()
    if not config.mongodb.uri:
        logger.warning(
            "MONGODB_URI not configured -- tool-call audit logging is disabled"
        )
        return

    client: Optional[AsyncMongoClient] = None
    try:
        client = AsyncMongoClient(
            config.mongodb.uri,
            minPoolSize=config.mongodb.min_pool_size,
            maxPoolSize=config.mongodb.max_pool_size,
            maxIdleTimeMS=config.mongodb.max_idle_time_ms,
            connectTimeoutMS=config.mongodb.connect_timeout_ms,
            serverSelectionTimeoutMS=config.mongodb.server_selection_timeout_ms,
        )
        pool = MongoDBPool(
            client=client,
            database_name=config.mongodb.database_name,
            collection_name=config.mongodb.collection_name,
            max_concurrent_operations=config.mongodb.max_concurrent_operations,
            max_concurrent_scale=config.mongodb.max_concurrent_scale,
        )
    except Exception as exc:
        # Misconfiguration (e.g. malformed URI) -- not something a retry fixes.
        logger.error(
            "Unexpected error creating MongoDB client -- audit logging disabled",
            error=str(exc),
        )
        if client is not None:
            await client.aclose()
        _pool = None
        return

    _pool = pool
    _indexes_ensured = False
    MONGO_POOL_CURRENT_LIMIT.set(config.mongodb.max_concurrent_operations)
    MONGO_POOL_ACTIVE.set(0)
    MONGO_POOL_UTILIZATION.set(0.0)
    logger.info(
        "MongoDB client created",
        database=config.mongodb.database_name,
        collection=config.mongodb.collection_name,
    )


async def ensure_indexes() -> None:
    """Create indexes once per process. Call after MongoDB is known reachable."""
    global _indexes_ensured

    if _pool is None or _indexes_ensured:
        return
    _indexes_ensured = True
    await _create_indexes(_pool)


async def disconnect_mongo() -> None:
    """Gracefully close the MongoDB connection pool."""
    global _pool

    if _pool is None:
        return

    try:
        await _pool.close()
        logger.info("MongoDB disconnected")
    except Exception as exc:
        logger.warning("Error closing MongoDB connection", error=str(exc))
    finally:
        _pool = None


# ---------------------------------------------------------------------------
# Index creation
# ---------------------------------------------------------------------------

async def _create_indexes(pool: MongoDBPool) -> None:
    """Create indexes on the tool_calls collection (idempotent)."""
    try:
        collection = pool.collection

        for field_name in _SINGLE_FIELD_INDEXES:
            await collection.create_index([(field_name, ASCENDING)], background=True)

        for key_list in _COMPOUND_INDEXES:
            await collection.create_index(key_list, background=True)

        logger.info(
            "MongoDB indexes ensured",
            collection=pool._collection_name,
            single_field=_SINGLE_FIELD_INDEXES,
        )
    except Exception as exc:
        logger.warning("Failed to create MongoDB indexes", error=str(exc))

    # TTL index for pagination_cache — auto-delete after 30 minutes
    try:
        cache_col = pool.database["pagination_cache"]
        await cache_col.create_index(
            "created_at", expireAfterSeconds=1800, background=True
        )
        logger.info("pagination_cache TTL index ensured")
    except Exception as exc:
        logger.warning(
            "Failed to create pagination_cache TTL index", error=str(exc)
        )
