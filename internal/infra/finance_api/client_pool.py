"""HTTP Client Pool for Finance API.

Manages pooled HTTP clients per token for connection reuse and token isolation.
Each unique token:account_id combination gets its own dedicated client.
"""

import asyncio
import json
import time
from typing import Dict, Optional

import httpx

from internal.config import get_config
from internal.infra.observability import get_logger
from internal.infra.observability.metrics import HTTP_CLIENT_POOL_EVICTIONS, HTTP_CLIENT_POOL_SIZE

logger = get_logger(__name__)

# Client pool: "token:account_id" -> httpx.AsyncClient
_client_pool: Dict[str, httpx.AsyncClient] = {}
_client_pool_access_times: Dict[str, float] = {}
_pool_lock = asyncio.Lock()

# Shared client for requests without credentials (fallback)
_shared_client: Optional[httpx.AsyncClient] = None
_shared_client_lock = asyncio.Lock()

# Background cleanup task
_cleanup_task: Optional[asyncio.Task] = None


async def _evict_oldest_client() -> None:
    """Evict the least recently used client from the pool."""
    global _client_pool, _client_pool_access_times
    
    if not _client_pool_access_times:
        return
    
    oldest_key = min(_client_pool_access_times.items(), key=lambda x: x[1])[0]
    
    async with _pool_lock:
        if oldest_key in _client_pool:
            client = _client_pool.pop(oldest_key)
            _client_pool_access_times.pop(oldest_key, None)
            HTTP_CLIENT_POOL_SIZE.set(len(_client_pool))
            HTTP_CLIENT_POOL_EVICTIONS.inc()
            try:
                await client.aclose()
                logger.debug("Evicted client from pool")
            except Exception as e:
                logger.warning("Error closing evicted client", error=str(e))


async def _cleanup_unused_clients() -> None:
    """Clean up clients that haven't been accessed recently."""
    global _client_pool, _client_pool_access_times

    config = get_config()
    cleanup_interval = config.http_client.pool_cleanup_interval

    current_time = time.time()
    cutoff_time = current_time - cleanup_interval

    clients_to_evict = []
    async with _pool_lock:
        for pool_key, last_access_time in list(_client_pool_access_times.items()):
            if last_access_time < cutoff_time:
                clients_to_evict.append(pool_key)

    for pool_key in clients_to_evict:
        async with _pool_lock:
            if pool_key in _client_pool:
                client = _client_pool.pop(pool_key)
                _client_pool_access_times.pop(pool_key, None)
                HTTP_CLIENT_POOL_SIZE.set(len(_client_pool))
                HTTP_CLIENT_POOL_EVICTIONS.inc()
                try:
                    await client.aclose()
                    logger.debug("Evicted unused client")
                except Exception as e:
                    logger.warning("Error closing evicted client", error=str(e))

    if clients_to_evict:
        logger.info("Cleaned up unused clients from pool", count=len(clients_to_evict))


async def start_cleanup_task() -> None:
    """Start background task to periodically clean up unused clients."""
    global _cleanup_task
    
    config = get_config()
    cleanup_interval = config.http_client.pool_cleanup_interval
    
    async def cleanup_loop():
        while True:
            try:
                await asyncio.sleep(cleanup_interval)
                await _cleanup_unused_clients()
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error("Error in client pool cleanup task", error=str(e), exc_info=True)

    _cleanup_task = asyncio.create_task(cleanup_loop())
    logger.info("Started client pool cleanup task", interval_seconds=cleanup_interval)


async def stop_cleanup_task() -> None:
    """Stop background cleanup task."""
    global _cleanup_task
    if _cleanup_task:
        _cleanup_task.cancel()
        try:
            await _cleanup_task
        except asyncio.CancelledError:
            pass
        _cleanup_task = None
        logger.info("Stopped client pool cleanup task")


def _normalize_token(token: Optional[str]) -> Optional[str]:
    """Normalize bearer token by removing 'Bearer ' prefix if present."""
    if not token:
        return None
    token = token.strip()
    if token.lower().startswith("bearer "):
        token = token[7:].strip()
    return token if token else None


async def get_http_client(
    bearer_token: Optional[str] = None,
    account_id: Optional[str] = None,
    mcp_session_id: Optional[str] = None,
    user_session_id: Optional[str] = None,
) -> httpx.AsyncClient:
    """
    Get or create an HTTP client with authentication headers.
    
    Uses a client pool keyed by token:account_id for scalability:
    - Same credentials = same client = connection reuse
    - Different credentials = different clients = full isolation
    
    Args:
        bearer_token: Bearer token for authentication
        account_id: Account ID header value
        mcp_session_id: MCP session ID for X-Metadata header
        user_session_id: User session ID for X-Metadata header
    
    Returns:
        Configured httpx.AsyncClient with credentials baked into headers
    """
    global _shared_client, _client_pool, _client_pool_access_times
    
    config = get_config()
    
    # Normalize token
    token = _normalize_token(bearer_token)
    acc_id = account_id.strip() if account_id else None
    
    # If we have credentials, use the per-user client pool
    if token or acc_id:
        # Create pool key from credentials
        if token and acc_id:
            pool_key = f"{token}:{acc_id}"
        elif token:
            pool_key = token
        else:
            pool_key = f"account:{acc_id}"
        
        # Check pool size and evict if needed
        async with _pool_lock:
            if len(_client_pool) >= config.http_client.pool_size and pool_key not in _client_pool:
                await _evict_oldest_client()
        
        # Get or create client from pool
        async with _pool_lock:
            if pool_key not in _client_pool:
                headers = {}
                if token:
                    headers["Authorization"] = f"Bearer {token}"
                if acc_id:
                    headers["X-Account-ID"] = acc_id
                
                # Add static X-Request-Source header
                headers["X-Request-Source"] = config.http_client.request_source
                
                # Add X-Metadata header with session IDs
                metadata = {}
                if mcp_session_id:
                    metadata["mcp_session_id"] = mcp_session_id
                if user_session_id:
                    metadata["user_session_id"] = user_session_id
                if metadata:
                    headers["X-Metadata"] = json.dumps(metadata)
                
                _client_pool[pool_key] = httpx.AsyncClient(
                    base_url=config.finance_api.base_url,
                    headers={**config.http_default_headers.to_dict(), **headers},
                    timeout=config.http_client.timeout,
                    limits=httpx.Limits(
                        max_keepalive_connections=config.http_client.max_keepalive,
                        max_connections=config.http_client.max_connections
                    )
                )
                HTTP_CLIENT_POOL_SIZE.set(len(_client_pool))
                logger.debug("Created new client in pool", pool_size=len(_client_pool))
            else:
                # Client exists - update X-Metadata header for this session
                client = _client_pool[pool_key]
                metadata = {}
                if mcp_session_id:
                    metadata["mcp_session_id"] = mcp_session_id
                if user_session_id:
                    metadata["user_session_id"] = user_session_id
                if metadata:
                    client.headers["X-Metadata"] = json.dumps(metadata)
                elif "X-Metadata" in client.headers:
                    del client.headers["X-Metadata"]
                # Ensure X-Request-Source is set
                if "X-Request-Source" not in client.headers:
                    client.headers["X-Request-Source"] = config.http_client.request_source
            
            _client_pool_access_times[pool_key] = time.time()
            client = _client_pool[pool_key]
            
            # Check if client was closed unexpectedly
            if client.is_closed:
                logger.warning("Client in pool was closed, recreating...")
                try:
                    await client.aclose()
                except Exception:
                    pass
                del _client_pool[pool_key]
                _client_pool_access_times.pop(pool_key, None)
                HTTP_CLIENT_POOL_SIZE.set(len(_client_pool))
                return await get_http_client(
                    bearer_token=bearer_token, 
                    account_id=account_id,
                    mcp_session_id=mcp_session_id,
                    user_session_id=user_session_id,
                )
            
            return client
    
    # No credentials - use shared client (fallback for unauthenticated requests)
    async with _shared_client_lock:
        if _shared_client is None or _shared_client.is_closed:
            if _shared_client is not None and _shared_client.is_closed:
                try:
                    await _shared_client.aclose()
                except Exception:
                    pass
            
            # Build headers for shared client
            shared_headers = {"X-Request-Source": config.http_client.request_source}
            metadata = {}
            if mcp_session_id:
                metadata["mcp_session_id"] = mcp_session_id
            if user_session_id:
                metadata["user_session_id"] = user_session_id
            if metadata:
                shared_headers["X-Metadata"] = json.dumps(metadata)
            
            _shared_client = httpx.AsyncClient(
                base_url=config.finance_api.base_url,
                headers={**config.http_default_headers.to_dict(), **shared_headers},
                timeout=config.http_client.timeout,
                limits=httpx.Limits(
                    max_keepalive_connections=config.http_client.max_keepalive,
                    max_connections=config.http_client.max_connections
                )
            )
            logger.debug("Created new shared HTTP client (no auth)")
        else:
            # Update X-Metadata header for this session
            metadata = {}
            if mcp_session_id:
                metadata["mcp_session_id"] = mcp_session_id
            if user_session_id:
                metadata["user_session_id"] = user_session_id
            if metadata:
                _shared_client.headers["X-Metadata"] = json.dumps(metadata)
            elif "X-Metadata" in _shared_client.headers:
                del _shared_client.headers["X-Metadata"]
            # Ensure X-Request-Source is set
            if "X-Request-Source" not in _shared_client.headers:
                _shared_client.headers["X-Request-Source"] = config.http_client.request_source
        
        return _shared_client


async def close_all_clients() -> None:
    """Close all HTTP clients (for graceful shutdown)."""
    global _client_pool, _shared_client
    
    # Close pooled clients
    async with _pool_lock:
        for client in _client_pool.values():
            try:
                await client.aclose()
            except Exception:
                pass
        _client_pool.clear()
        _client_pool_access_times.clear()
        HTTP_CLIENT_POOL_SIZE.set(0)
    
    # Close shared client
    async with _shared_client_lock:
        if _shared_client:
            try:
                await _shared_client.aclose()
            except Exception:
                pass
            _shared_client = None
    
    logger.info("Closed all HTTP clients")


def get_pool_stats() -> Dict[str, int]:
    """Get current pool statistics (for monitoring/debugging)."""
    return {
        "pool_size": len(_client_pool),
        "has_shared_client": _shared_client is not None and not _shared_client.is_closed
    }
