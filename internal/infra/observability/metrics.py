"""Prometheus metrics definitions for the MCP server.

Single source of truth for all metric objects. Every instrumented module
imports from here — no metric is defined inline elsewhere.

Uses the default REGISTRY so process-level collectors
(process_cpu_seconds_total, process_resident_memory_bytes, …) are
included automatically.
"""

import os
import time

from prometheus_client import Counter, Gauge, Histogram, Info

# ---------------------------------------------------------------------------
# Category 1: HTTP Request Metrics  (request_logging.py dispatch)
# ---------------------------------------------------------------------------

HTTP_REQUESTS_TOTAL = Counter(
    "mcp_http_requests_total",
    "Total HTTP requests",
    labelnames=["method", "path", "status_code"],
)

HTTP_REQUEST_DURATION = Histogram(
    "mcp_http_request_duration_seconds",
    "HTTP request duration in seconds",
    labelnames=["method", "path", "status_code"],
    buckets=(0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0),
)

# ---------------------------------------------------------------------------
# Category 2: MCP Tool Call Metrics  (middleware.py on_call_tool)
# ---------------------------------------------------------------------------

TOOL_CALLS_TOTAL = Counter(
    "mcp_tool_calls_total",
    "Total MCP tool calls",
    labelnames=["tool_name", "status", "failure_stage"],
)

TOOL_CALL_DURATION = Histogram(
    "mcp_tool_call_duration_seconds",
    "Tool call duration in seconds",
    labelnames=["tool_name", "status"],
    buckets=(0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0, 30.0),
)

# ---------------------------------------------------------------------------
# Category 3: Upstream Finance API Metrics  (tools_common.py api_request)
# ---------------------------------------------------------------------------

UPSTREAM_REQUESTS_TOTAL = Counter(
    "mcp_upstream_requests_total",
    "Total upstream Finance API requests",
    labelnames=["method", "path", "status_code", "error_code"],
)

UPSTREAM_REQUEST_DURATION = Histogram(
    "mcp_upstream_request_duration_seconds",
    "Upstream Finance API request duration in seconds",
    labelnames=["method", "path", "status_code"],
    buckets=(0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0),
)

# ---------------------------------------------------------------------------
# Category 4: HTTP Client Pool  (client_pool.py)
# ---------------------------------------------------------------------------

HTTP_CLIENT_POOL_SIZE = Gauge(
    "mcp_http_client_pool_size",
    "Current number of HTTP clients in the pool",
)

HTTP_CLIENT_POOL_EVICTIONS = Counter(
    "mcp_http_client_pool_evictions_total",
    "Total HTTP client pool evictions",
)

# ---------------------------------------------------------------------------
# Category 5: MongoDB Pool Gauges  (mongo/client.py)
# ---------------------------------------------------------------------------

MONGO_POOL_ACTIVE = Gauge(
    "mcp_mongo_pool_active_operations",
    "Current active MongoDB operations",
)

MONGO_POOL_CURRENT_LIMIT = Gauge(
    "mcp_mongo_pool_current_limit",
    "Current MongoDB semaphore limit",
)

MONGO_POOL_UTILIZATION = Gauge(
    "mcp_mongo_pool_utilization_ratio",
    "MongoDB pool utilization (active / current_limit)",
)

# ---------------------------------------------------------------------------
# Category 6: Semaphore Scale Events  (mongo/client.py)
# ---------------------------------------------------------------------------

MONGO_SEMAPHORE_SCALE_TOTAL = Counter(
    "mcp_mongo_semaphore_scale_total",
    "MongoDB semaphore scale events",
    labelnames=["direction"],
)

# ---------------------------------------------------------------------------
# Category 7: Background Write Metrics
# ---------------------------------------------------------------------------

# 7a — MongoDB tracker  (tracker.py _write_document)
MONGO_WRITE_TOTAL = Counter(
    "mcp_mongo_write_total",
    "Total MongoDB background write attempts",
    labelnames=["result"],
)

MONGO_WRITE_RETRIES = Counter(
    "mcp_mongo_write_retries_total",
    "Total MongoDB write retry attempts",
)

# 7b — S3 WORM archiver  (s3/client.py put_object)
S3_WRITE_TOTAL = Counter(
    "mcp_s3_write_total",
    "Total S3 WORM background write attempts",
    labelnames=["result"],
)

S3_WRITE_RETRIES = Counter(
    "mcp_s3_write_retries_total",
    "Total S3 WORM write retry attempts",
)

# ---------------------------------------------------------------------------
# Category 8: OAuth MongoDB Health  (middleware.py, server.py)
# ---------------------------------------------------------------------------

MONGO_AUDIT_HEALTHY = Gauge(
    "mcp_mongo_audit_healthy",
    "Whether audit MongoDB is reachable (1=yes, 0=no)",
)

OAUTH_MONGO_HEALTHY = Gauge(
    "mcp_oauth_mongo_healthy",
    "Whether OAuth MongoDB is reachable (1=yes, 0=no)",
)

OAUTH_STORAGE_ERRORS_TOTAL = Counter(
    "mcp_oauth_storage_errors_total",
    "OAuth storage errors caught by OAuthStorageErrorMiddleware",
    labelnames=["error_type"],
)

# ---------------------------------------------------------------------------
# Category 9: App Info
# ---------------------------------------------------------------------------

APP_INFO = Info(
    "mcp_app",
    "Application metadata",
)

_APP_START_TIME = time.time()


def setup_metrics() -> None:
    """Initialise app-info metrics.  Called once at startup from app/main.py."""
    APP_INFO.info({
        "version": os.environ.get("SERVICE_VERSION", "unknown"),
        "environment": os.environ.get("ENVIRONMENT", "production"),
        "start_time": str(_APP_START_TIME),
    })
