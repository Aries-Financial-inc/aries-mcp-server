# Aries Public MCP Server Dockerfile
# Multi-stage build with non-root user for security
# Uses Alpine Linux for smaller image size

# ============================================================================
# Stage 1: Builder
# ============================================================================
FROM python:3.13.14-alpine3.23 AS builder

WORKDIR /build

# Patch CVE-2026-22184 / CVE-2026-85091: upgrade zlib to fixed version >= 1.3.2-r1
# Install build dependencies
RUN apk add --no-cache \
    "zlib>=1.3.2-r1" \
    "musl>=1.2.5-r22" \
    ca-certificates \
    gcc \
    musl-dev \
    libffi-dev \
    openssl-dev \
    python3-dev \
    build-base

# Install uv
COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /bin/

# Copy dependency files
COPY pyproject.toml uv.lock ./

# Create virtual environment, install build tools, sync dependencies, then cleanup
ENV VIRTUAL_ENV=/build/.venv
ENV PATH="/build/.venv/bin:$PATH"
RUN uv venv /build/.venv && \
    uv pip install setuptools==80.10.1 wheel==0.46.3 && \
    uv sync --frozen --no-dev --no-install-project && \
    uv pip uninstall setuptools wheel

# ============================================================================
# Stage 2: Frontend builder (client-ID page React bundle)
# ============================================================================
FROM node:20-alpine AS frontend-builder

# The repo layout is mirrored so vite's outDir ("../../internal/transport/mcp/
# static/authorize", relative to the package) lands at a predictable path.
WORKDIR /build/frontend/authorize-ui

COPY frontend/authorize-ui/package.json frontend/authorize-ui/package-lock.json ./
# --ignore-scripts: don't let dependency lifecycle scripts execute arbitrary
# code at install time (supply-chain hardening). esbuild/rollup natives arrive
# via optionalDependencies, so the build does not need postinstall scripts.
RUN npm ci --ignore-scripts

# Source is copied file-by-file rather than as a whole directory as a guard
# (independent of .dockerignore): `COPY frontend/authorize-ui/ ./` would
# overlay any host node_modules (glibc rollup/esbuild binaries) onto this
# musl image and break the build.
COPY frontend/authorize-ui/tsconfig.json frontend/authorize-ui/vite.config.ts ./
COPY frontend/authorize-ui/src ./src
RUN npm run build

# ============================================================================
# Stage 3: Runtime
# ============================================================================
FROM python:3.13.14-alpine3.23 AS runtime

# Patch CVE-2026-22184 / CVE-2026-85091: upgrade zlib to fixed version >= 1.3.2-r1
# then install required runtime shared libraries — all in one layer.
# openssl/sqlite floors: CVE set fixed in openssl 3.5.8-r0 / sqlite-libs
# 3.53.4-r0 (Inspector 2026-08); the base image ships older builds.
# util-linux: removing the util-linux metapackage leaves its libraries behind,
# and the scanner reports them under util-linux. They are upgraded to the
# fixed 2.41.6-r1 build (CVE-2026-53612/53613/53614/76642/78408/78410).
RUN apk add --no-cache \
    "zlib>=1.3.2-r1" \
    "musl>=1.2.5-r22" \
    libffi \
    "openssl>=3.5.8-r0" \
    "libssl3>=3.5.8-r0" \
    "libcrypto3>=3.5.8-r0" \
    "sqlite-libs>=3.53.4-r0" \
    "util-linux>=2.41.6-r1" \
    "util-linux-misc>=2.41.6-r1" \
    "libblkid>=2.41.6-r1" \
    "libmount>=2.41.6-r1" \
    "libuuid>=2.41.6-r1" \
    "libsmartcols>=2.41.6-r1"

RUN apk del util-linux 2>/dev/null || true

# The app runs from /app/.venv and never invokes pip, so the base interpreter's
# pip is removed. pip vendors its own certifi, urllib3, msgpack and setuptools,
# and no released pip vendors fixed versions of all of them (pip 26.2.2 still
# ships urllib3 2.7.0, msgpack 1.1.2 and setuptools 70.3.0), so pinning pip
# cannot clear the scanner findings.
RUN python -m pip uninstall -y pip

# Security: Create non-root user
ARG UID=1000
ARG GID=1000
RUN addgroup -g ${GID} appgroup && \
    adduser -u ${UID} -G appgroup -h /home/appuser -s /bin/sh -D appuser

# Set working directory
WORKDIR /app

# Copy virtual environment from builder
COPY --from=builder /build/.venv /app/.venv
ENV PATH="/app/.venv/bin:$PATH"

# Python runtime safety
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app

# Copy application code
COPY --chown=appuser:appgroup . .

# Overwrite the committed client-ID page bundle with a freshly built one
COPY --from=frontend-builder --chown=appuser:appgroup \
    /build/internal/transport/mcp/static/authorize \
    /app/internal/transport/mcp/static/authorize

# Prepare runtime directories
RUN mkdir -p /app/logs && \
    chown -R appuser:appgroup /app

# Switch to non-root user
USER appuser

# Expose port
EXPOSE 8001

# Default environment variables
ENV MCP_SERVER_HOST=0.0.0.0 \
    MCP_SERVER_PORT=8001 \
    LOG_LEVEL=INFO \
    ENVIRONMENT=staging

# Run the application
CMD ["python", "-m", "app.main"]

