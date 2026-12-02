"""Finance API infrastructure module."""

from .client_pool import (
    get_http_client,
    get_pool_stats,
    start_cleanup_task,
    stop_cleanup_task,
    close_all_clients,
)

__all__ = [
    "get_http_client",
    "get_pool_stats",
    "start_cleanup_task",
    "stop_cleanup_task",
    "close_all_clients",
]

