"""MCP Server Application Entry Point.

Configures and runs the MCP server for Finance.dev API tools.
"""

import os
import sys

# Add project root to path for imports
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from internal.config import get_config
from internal.infra.observability import setup_logging, get_logger, RequestLoggingMiddleware, setup_metrics
from internal.infra.finance_api import start_cleanup_task, stop_cleanup_task, close_all_clients
from internal.infra.mongo.watchdog import MongoUnavailableError, restart_requested
from internal.transport.mcp import mcp
from internal.transport.mcp.middleware import (
    ClientIDPromptMiddleware,
    MCPMethodNotAllowedMiddleware,
    OAuthDiscoveryHintMiddleware,
    OAuthStorageErrorMiddleware,
    ToolCallTrackingMiddleware,
)
from starlette.middleware import Middleware as ASGIMiddleware

# Import tools to register them with the mcp instance
from internal.transport.mcp import tools  # noqa: F401
from internal.transport.mcp.tools_orders import apply_trading_tools_flag
from internal.transport.mcp.tools_prediction import apply_primary_prediction_tools_flag

# Register tool-call audit logging middleware (fire-and-forget MongoDB writes)
mcp.add_middleware(ToolCallTrackingMiddleware())

# Prediction tools (PRIMARY_PREDICTION_TOOL_NAMES) stay hidden unless
# PRIMARY_PREDICTION_TOOLS_ENABLED.
apply_primary_prediction_tools_flag(mcp, get_config().server.primary_prediction_tools_enabled)

# Order tools (TRADING_TOOL_NAMES) are hidden when TRADING_TOOLS_ENABLED is false.
apply_trading_tools_flag(mcp, get_config().server.trading_tools_enabled)

# HTTP middleware for DCR flow — passed to mcp.run() so it is included in the
# Starlette app that uvicorn actually serves (http_app() returns a new instance
# each call, so add_middleware on a throwaway instance would have no effect).
_http_middleware = [
    ASGIMiddleware(RequestLoggingMiddleware),
    ASGIMiddleware(OAuthStorageErrorMiddleware),
    ASGIMiddleware(OAuthDiscoveryHintMiddleware),
    ASGIMiddleware(MCPMethodNotAllowedMiddleware),
    ASGIMiddleware(ClientIDPromptMiddleware),
]


_RESTART_EXIT_CODE = 1


def main():
    """Main entry point for the MCP server."""
    config = get_config()
    
    setup_logging(config.observability.log_level)
    setup_metrics()

    logger = get_logger(__name__)
    logger.info("Starting Aries MCP Server",
                host=config.server.host,
                port=config.server.port)

    try:
        mcp.run(
            transport="http",
            host=config.server.host,
            port=config.server.port,
            middleware=_http_middleware,
            stateless_http=config.server.stateless_http,
        )
    except MongoUnavailableError:
        pass  # logged by the startup gate; exit code handled below

    _exit_if_restart_requested(logger)


def _exit_if_restart_requested(logger) -> None:
    """Exit non-zero when the MongoDB startup gate gave up.

    uvicorn returns normally after a failed lifespan startup, so without this
    the process would exit 0. (The runtime watchdog's SIGTERM path never gets
    here: uvicorn re-raises the signal after shutdown and the process exits 143.)
    """
    reason = restart_requested()
    if reason:
        logger.critical("Exiting for restart", reason=reason, exit_code=_RESTART_EXIT_CODE)
        sys.exit(_RESTART_EXIT_CODE)


async def run_with_lifecycle():
    """Run server with proper lifecycle management."""
    config = get_config()
    setup_logging(config.observability.log_level)
    setup_metrics()
    logger = get_logger(__name__)

    try:
        await start_cleanup_task()
        
        logger.info("Starting Aries MCP Server", 
                    host=config.server.host, 
                    port=config.server.port)
        
        mcp.run(
            transport="http",
            host=config.server.host,
            port=config.server.port,
            middleware=_http_middleware,
            stateless_http=config.server.stateless_http,
        )
    finally:
        await stop_cleanup_task()
        await close_all_clients()
        logger.info("MCP Server shutdown complete")


if __name__ == "__main__":
    main()
