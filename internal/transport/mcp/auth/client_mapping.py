"""Persistent mapping from DCR-generated client_ids to real Aries client_ids.

Aries does NOT support Dynamic Client Registration (DCR). MCP clients like
Claude.ai auto-generate a random UUID as their client_id during DCR. This UUID
is meaningless to Aries. The ClientIDPromptMiddleware collects the user's
real Aries-issued client_id and stores the mapping here so the proxy can
use it when building the upstream authorization URL and exchanging tokens.

Pre-registered mode only (OAUTH_ACCEPT_PRE_REGISTERED_CLIENT_IDS=true). In
service-key mode every user signs in with the one service client key, so no
per-user mapping is written or read by sign-in and this module is bypassed.

Storage strategy:
  - MongoDB (permanent): persists across server restarts so returning users
    with the same DCR client_id don't have to re-enter their Aries ID.
  - In-memory dict (hot cache): avoids a DB round-trip on every /authorize
    and token exchange. Populated on write and on cache-miss reads.
  - Graceful fallback: if MongoDB is not configured or unavailable, the
    in-memory dict is used alone.

The mapping is also stashed in upstream_token_set.raw_token_data for the
refresh token path (independent of this module).

Only a client_id specific to one user (a DCR UUID, or the user's own Aries
id) may key a stored mapping. A CIMD client_id such as Claude.ai's
https://claude.ai/oauth/mcp-oauth-client-metadata names the MCP client software
and every one of its users sends it, so the Aries id chosen for it is
carried in ``flow_aries_client_id`` for that one /authorize request instead.
"""

from __future__ import annotations

from contextvars import ContextVar

from internal.infra.observability import get_logger

logger = get_logger(__name__)

_COLLECTION_NAME = "client_id_mappings"

_cache: dict[str, str] = {}

# The Aries client_id for a shared client_id: entered on the form, or the one
# remembered in the user's browser. Set by ClientIDPromptMiddleware around one
# /authorize request and read by the proxy when it builds that request's upstream
# authorize URL. Never stored on the server.
flow_aries_client_id: ContextVar[str | None] = ContextVar(
    "flow_aries_client_id", default=None
)


def _get_collection():
    """Return the MongoDB collection for client_id mappings, or None."""
    try:
        from internal.infra.mongo import get_mongo_pool
        pool = get_mongo_pool()
        if pool is None:
            return None
        return pool.database[_COLLECTION_NAME]
    except Exception:
        return None


async def async_set_aries_client_id(
    dcr_client_id: str, aries_client_id: str
) -> None:
    """Store a mapping (cache write + awaited MongoDB persist).

    Called from the middleware's Phase 1 (form submission) and the
    pre-registered self-map pass-through. The MongoDB write is awaited — the
    caller immediately triggers a follow-up /authorize request that may land on
    a different pod whose cache does not have the entry, so the mapping must be
    durable before the response is returned. Mongo errors are swallowed inside
    _persist_to_mongo (logged), so the flow still works cache-only when MongoDB
    is unavailable.

    Enforces 1:1: one Aries client_id maps to exactly one DCR client_id.
    If another DCR UUID already points to the same Aries ID (e.g. user
    reconnected and Claude generated a new UUID), the stale entry is evicted
    from both the cache and MongoDB.
    """
    # Evict stale cache entries that point to the same Aries client_id
    stale_keys = [
        k for k, v in _cache.items()
        if v == aries_client_id and k != dcr_client_id
    ]
    for k in stale_keys:
        del _cache[k]
        logger.info("client_id_mapping_evicted_stale")

    _cache[dcr_client_id] = aries_client_id
    logger.info("client_id_mapping_created")
    await _persist_to_mongo(dcr_client_id, aries_client_id)


_index_ensured = False


async def _ensure_index(collection) -> None:
    """Create a secondary index on aries_client_id (idempotent, once per process)."""
    global _index_ensured
    if _index_ensured:
        return
    try:
        await collection.create_index("aries_client_id")
        _index_ensured = True
    except Exception as exc:
        logger.debug("client_id_mapping_index_create_failed", error=str(exc))


async def _persist_to_mongo(dcr_client_id: str, aries_client_id: str) -> None:
    """Evict stale mappings and upsert the new one into MongoDB (fire-and-forget)."""
    try:
        collection = _get_collection()
        if collection is None:
            return
        await _ensure_index(collection)
        # Delete any stale docs where a different DCR UUID points to the same
        # Aries client_id (user reconnected with a new DCR session).
        result = await collection.delete_many({
            "aries_client_id": aries_client_id,
            "_id": {"$ne": dcr_client_id},
        })
        if result.deleted_count:
            logger.info(
                "client_id_mapping_evicted_stale_from_db",
                deleted_count=result.deleted_count,
            )
        await collection.update_one(
            {"_id": dcr_client_id},
            {"$set": {"aries_client_id": aries_client_id}},
            upsert=True,
        )
        logger.debug("client_id_mapping_persisted")
    except Exception as exc:
        logger.warning(
            "client_id_mapping_persist_failed",
            error=str(exc),
        )


def get_aries_client_id(dcr_client_id: str) -> str | None:
    """Sync lookup from in-memory cache. Returns None on cache miss.

    Used by the proxy (where the raw_token_data fallback covers restarts)
    and by the middleware's Phase 2 fast-path check.
    """
    return _cache.get(dcr_client_id)


async def async_get_aries_client_id(dcr_client_id: str) -> str | None:
    """Async lookup: checks cache first, then falls back to MongoDB.

    Used by the middleware before showing the form, so that returning users
    whose mapping is in MongoDB (but not yet in the cache after a restart)
    skip the form entirely.
    """
    cached = _cache.get(dcr_client_id)
    if cached is not None:
        return cached
    try:
        collection = _get_collection()
        if collection is None:
            return None
        doc = await collection.find_one({"_id": dcr_client_id})
        if doc and doc.get("aries_client_id"):
            _cache[dcr_client_id] = doc["aries_client_id"]
            logger.debug("client_id_mapping_loaded_from_db")
            return doc["aries_client_id"]
    except Exception as exc:
        logger.warning(
            "client_id_mapping_db_lookup_failed",
            error=str(exc),
        )
    return None
