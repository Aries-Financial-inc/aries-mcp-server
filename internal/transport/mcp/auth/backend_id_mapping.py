"""Persistent mapping from upstream client_ids to backend user profiles.

After the OAuth flow completes, ``GET /v1/users/me`` is called to fetch the
authenticated user's profile.  The full profile is persisted to MongoDB and
the ``id`` field (backend_id) is cached in-memory for fast lookup on every
tool call.

Storage strategy (mirrors client_mapping.py):
  - MongoDB (permanent): stores the **full user profile** so it persists
    across server restarts and is available for analytics / audit.
  - In-memory dict (hot cache): maps ``client_id -> backend_id`` (string)
    to avoid a DB round-trip on every tool call.
  - Graceful fallback: if MongoDB is not configured or unavailable, the
    in-memory dict is used alone.

The backend_id is also stashed in upstream_token_set.raw_token_data
(as ``_backend_user_id``) so it survives token rotation independently.
"""

from __future__ import annotations

import asyncio
from typing import Any, Dict, Optional

from internal.infra.observability import get_logger

logger = get_logger(__name__)

_COLLECTION_NAME = "backend_id_mappings"

_cache: dict[str, str] = {}  # client_id -> backend_id (str)
_background_tasks: set[asyncio.Task] = set()


def _get_collection():
    """Return the MongoDB collection for backend_id mappings, or None."""
    try:
        from internal.infra.mongo import get_mongo_pool
        pool = get_mongo_pool()
        if pool is None:
            return None
        return pool.database[_COLLECTION_NAME]
    except Exception:
        return None


def set_backend_id(client_id: str, backend_id: str, user_profile: Optional[Dict[str, Any]] = None) -> None:
    """Store a mapping (sync cache write + async MongoDB persist).

    Called after a successful /v1/users/me response during OAuth completion.
    The cache is updated immediately; the MongoDB write is fire-and-forget so
    it never blocks the response.

    Args:
        client_id: The upstream OAuth client_id.
        backend_id: The user's numeric ID (from profile ``id`` field), as a string.
        user_profile: The full /v1/users/me response dict (persisted to MongoDB).
    """
    _cache[client_id] = backend_id
    logger.info("backend_id_mapping_created", backend_id=backend_id)
    try:
        task = asyncio.create_task(_persist_to_mongo(client_id, backend_id, user_profile))
        _background_tasks.add(task)
        task.add_done_callback(_background_tasks.discard)
    except RuntimeError:
        pass


async def _persist_to_mongo(
    client_id: str,
    backend_id: str,
    user_profile: Optional[Dict[str, Any]] = None,
) -> None:
    """Upsert the mapping + full user profile into MongoDB (fire-and-forget)."""
    try:
        collection = _get_collection()
        if collection is None:
            return

        doc: Dict[str, Any] = {"backend_id": backend_id}
        if user_profile:
            doc["user_profile"] = user_profile

        await collection.update_one(
            {"_id": client_id},
            {"$set": doc},
            upsert=True,
        )
        logger.debug("backend_id_mapping_persisted")
    except Exception as exc:
        logger.warning(
            "backend_id_mapping_persist_failed",
            error=str(exc),
        )


def get_backend_id(client_id: str) -> str | None:
    """Sync lookup from in-memory cache. Returns None on cache miss.

    Used on every tool call by the middleware to resolve backend_id.
    """
    return _cache.get(client_id)


async def async_get_backend_id(client_id: str) -> str | None:
    """Async lookup: checks cache first, then falls back to MongoDB.

    Handles the cold-start case where the cache is empty after a server
    restart but the mapping exists in MongoDB from a previous session.
    """
    cached = _cache.get(client_id)
    if cached is not None:
        return cached
    try:
        collection = _get_collection()
        if collection is None:
            return None
        doc = await collection.find_one({"_id": client_id})
        if doc and doc.get("backend_id"):
            _cache[client_id] = doc["backend_id"]
            logger.debug("backend_id_mapping_loaded_from_db")
            return doc["backend_id"]
    except Exception as exc:
        logger.warning(
            "backend_id_mapping_db_lookup_failed",
            error=str(exc),
        )
    return None
