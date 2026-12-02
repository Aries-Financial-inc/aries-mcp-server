"""MCP Transport Layer - Server setup.

Sets up the FastMCP server and registers tool handlers.
Supports OAuth 2.1 authentication via OAuthProxy pattern.
"""

import asyncio
import json
import re
from contextlib import asynccontextmanager
from pathlib import Path

from fastmcp import FastMCP
from mcp.types import Icon
from pydantic import AnyHttpUrl
from starlette.requests import Request
from starlette.responses import JSONResponse, FileResponse, PlainTextResponse, Response

from pymongo import AsyncMongoClient

from internal.config import get_config
from internal.infra.observability import get_logger

# Per-client ping timeout for /health, kept below typical probe timeouts.
_HEALTH_PING_TIMEOUT_S = 2.0

# Static files directory for fonts
_STATIC_DIR = Path(__file__).parent / "static"

logger = get_logger(__name__)

# Module-level reference to the OAuth MongoDB client for lifecycle management.
# Set during _create_oauth_auth() when storage_backend="mongodb".
_oauth_mongo_client: AsyncMongoClient | None = None


def get_oauth_mongo_client() -> AsyncMongoClient | None:
    """Return the OAuth MongoDB client, or None if not using MongoDB storage."""
    return _oauth_mongo_client

# Path to the MCP manifest file
MANIFEST_PATH = Path(__file__).parent.parent.parent.parent / ".well-known" / "mcp" / "manifest.json"
GLAMA_CLAIM_PATH = MANIFEST_PATH.parent.parent / "glama.json"

def build_server_instructions(*, trading: bool = True, prediction: bool = True) -> str:
    """The initialize-response instructions, naming only the features this deployment serves.

    *trading* follows TRADING_TOOLS_ENABLED and *prediction* follows
    PRIMARY_PREDICTION_TOOLS_ENABLED. With trading off the instructions must not
    describe order placement: OpenAI's plugin guidelines (1.2.d, 6.1) require
    descriptions that match what the server actually does.
    """
    use_for = "stock market questions and trading" if trading else "stock market questions"
    prediction_markets = "prediction markets; " if prediction else ""
    confirm = (
        "Before placing, changing or cancelling an order, follow the confirmation rules in "
        "that tool's description. "
        if trading else ""
    )
    return (
        "Finance.dev MCP, also called the Aries MCP Server (Finance.dev is the Aries "
        f"developer platform; both names mean this server). Use it for {use_for}: "
        "real-time and historical prices for stocks, ETFs, indices and options; "
        "a stock screener (valuation, growth, financial statements, dividends, analyst "
        "estimates and ratings); options chains and options screening (by calls or puts, "
        "strike, expiry and volume; top option gainers; most-traded contracts; unusual options "
        "activity); fundamentals and financial statements; analyst ratings and estimates; SEC "
        "filings; earnings call transcripts; insider and institutional ownership; earnings, "
        "economic and IPO calendars; news and sentiment; technical indicators; alternative "
        f"data; {prediction_markets}and the signed-in user's Aries accounts (live and paper "
        "trading), balances, positions, orders and watchlists. Resolve company names to "
        f"tickers with search_symbols. {confirm}Docs: https://finance.dev/mcp-server"
    )


# Sent to clients in the MCP initialize response; models read it to decide when to
# use this server. Keep the two names together so agents treat them as one server.
# This is the full text; _create_mcp_server trims it to the enabled features.
SERVER_INSTRUCTIONS = build_server_instructions()

# serverInfo.version in the initialize response. Without it FastMCP reports its own
# package version. Keep it equal to the release tag and to "version" in server.json and
# .well-known/mcp/manifest.json (tests/unit/test_manifest_and_server_info.py checks both).
SERVER_VERSION = "1.3.0"

# Shown by MCP clients next to the server name (serverInfo.websiteUrl / icons).
SERVER_WEBSITE_URL = "https://finance.dev/mcp-server"
SERVER_ICONS = [Icon(src="https://finance.dev/favicon.svg", mimeType="image/svg+xml", sizes=["any"])]


def _create_oauth_auth():
    """Create OAuth authentication provider using OAuthProxy.

    OAuthProxy acts as a bridge between MCP clients (like Claude.ai)
    and the upstream OAuth provider (aries.com).

    Flow:
    1. MCP client connects and discovers OAuth endpoints via /.well-known/oauth-authorization-server
    2. Client registers via /register (DCR)
    3. Client initiates auth via /authorize
    4. OAuthProxy redirects to upstream provider
    5. User authenticates at upstream provider
    6. Upstream redirects back to /auth/callback
    7. OAuthProxy exchanges code for tokens
    8. Client receives tokens via /token endpoint

    Returns:
        OAuthProxy instance if OAuth is enabled and configured, None otherwise.
    """
    config = get_config()

    if not config.oauth.enabled:
        logger.info("OAuth authentication is disabled")
        return None

    # Validate required OAuth configuration
    # Note: upstream_client_secret is optional for PKCE-only public client flows
    # Note: jwks_uri/issuer/audience optional - when unset, use passthrough (Aries validates on tool calls)
    # Note: upstream_client_id is optional when accept_pre_registered_client_ids is enabled
    #       (pre-registered clients use their own client_id as upstream client_id)
    required_fields = [
        ("base_url", config.oauth.base_url),
        ("upstream_authorization_endpoint", config.oauth.upstream_authorization_endpoint),
        ("upstream_token_endpoint", config.oauth.upstream_token_endpoint),
    ]
    # upstream_client_id only required if NOT using pre-registered client IDs
    if not config.oauth.accept_pre_registered_client_ids:
        required_fields.append(("upstream_client_id", config.oauth.upstream_client_id))
    if config.oauth.jwks_uri:
        required_fields.extend([
            ("jwks_uri", config.oauth.jwks_uri),
            ("issuer", config.oauth.issuer),
            ("audience", config.oauth.audience),
        ])

    # Service-key mode is a public client: PKCE is what protects the code exchange, so
    # it cannot run without it, and a configured secret is never sent.
    if config.oauth.uses_service_key:
        if not config.oauth.forward_pkce:
            logger.error("OAuth service-key mode requires OAUTH_FORWARD_PKCE=true")
            raise ValueError(
                "OAuth service-key mode signs in as a public client and needs PKCE: "
                "set OAUTH_FORWARD_PKCE=true."
            )
        if config.oauth.upstream_client_secret:
            logger.warning(
                "OAUTH_UPSTREAM_CLIENT_SECRET is set but ignored: service-key mode signs "
                "in with the client_id and PKCE only."
            )
    elif not config.oauth.upstream_client_secret:
        logger.warning(
            "OAuth client_secret not configured - using PKCE-only public client mode. "
            "This is less secure than using both client_secret and PKCE."
        )

    missing_fields = [name for name, value in required_fields if not value]
    if missing_fields:
        logger.error(
            "OAuth is enabled but missing required configuration",
            missing_fields=missing_fields
        )
        raise ValueError(
            f"OAuth is enabled but missing required configuration: {', '.join(missing_fields)}"
        )

    # An empty allowlist fails closed: every client registration is refused. Stop here
    # instead of starting a server on which no one can sign in.
    if not config.oauth.allowed_client_redirect_uri_patterns:
        logger.error("OAuth is enabled but OAUTH_ALLOWED_CLIENT_REDIRECT_URIS is empty")
        raise ValueError(
            "OAuth is enabled but OAUTH_ALLOWED_CLIENT_REDIRECT_URIS is empty, so no MCP "
            "client could register. Set it to the MCP clients' callback patterns."
        )

    # Import auth modules (only when OAuth is enabled)
    try:
        from fastmcp.server.auth.providers.jwt import JWTVerifier
        from key_value.aio.stores.memory import MemoryStore

        from internal.transport.mcp.auth.passthrough_token_verifier import (
            PassthroughTokenVerifier,
        )
        from internal.transport.mcp.auth.aries_token_verifier import (
            AriesJWTVerifier,
        )
    except ImportError as e:
        logger.error(
            "Failed to import FastMCP auth modules. "
            "Ensure fastmcp>=2.12.0 is installed with auth support.",
            error=str(e)
        )
        raise ImportError(
            "FastMCP auth modules not available. "
            "Please upgrade fastmcp to version >=2.12.0"
        ) from e

    # Create storage backend based on configuration
    global _oauth_mongo_client
    if config.oauth.storage_backend == "mongodb":
        if not config.oauth.mongodb_uri:
            raise ValueError(
                "MONGODB_URI is required when OAUTH_STORAGE_BACKEND=mongodb"
            )
        try:
            from key_value.aio.stores.mongodb import MongoDBStore

            # Create a pre-configured AsyncMongoClient with app-level timeouts
            # instead of letting MongoDBStore create one with driver defaults
            # (20s socket/connect — far too slow for production failover).
            _oauth_mongo_client = AsyncMongoClient(
                config.oauth.mongodb_uri,
                connectTimeoutMS=config.oauth.mongodb_connect_timeout_ms,
                serverSelectionTimeoutMS=config.oauth.mongodb_server_selection_timeout_ms,
                socketTimeoutMS=config.oauth.mongodb_socket_timeout_ms,
                minPoolSize=config.oauth.mongodb_min_pool_size,
                maxPoolSize=config.oauth.mongodb_max_pool_size,
                maxIdleTimeMS=config.oauth.mongodb_max_idle_time_ms,
            )

            client_storage = MongoDBStore(
                client=_oauth_mongo_client,
                db_name=config.oauth.mongodb_database,
                coll_name=config.oauth.mongodb_collection,
            )
            logger.info(
                "OAuth storage: MongoDB (custom client with app-level timeouts)",
                connect_timeout_ms=config.oauth.mongodb_connect_timeout_ms,
                server_selection_timeout_ms=config.oauth.mongodb_server_selection_timeout_ms,
                socket_timeout_ms=config.oauth.mongodb_socket_timeout_ms,
            )

        except ImportError as e:
            logger.error(
                "MongoDB storage requested but py-key-value-aio[mongodb] not installed",
                error=str(e)
            )
            raise ImportError(
                "MongoDB storage requires py-key-value-aio[mongodb]. "
                "Install with: pip install 'py-key-value-aio[mongodb]'"
            ) from e
    else:
        client_storage = MemoryStore()
        logger.info("OAuth storage: in-memory (data will not persist across restarts)")

    # Build audience list: primary + additional (for pre-registered client tokens)
    audience_list: list[str] = []
    if config.oauth.audience:
        audience_list.append(config.oauth.audience)
    if config.oauth.additional_audiences:
        audience_list.extend(
            a.strip() for a in config.oauth.additional_audiences.split(",") if a.strip()
        )
    # Tokens from api.aries.com may use API URL as aud/iss
    issuer_list: list[str] = []
    if config.oauth.issuer:
        issuer_list.append(config.oauth.issuer)
    if config.oauth.upstream_token_endpoint:
        from urllib.parse import urlparse
        parsed = urlparse(config.oauth.upstream_token_endpoint)
        api_origin = f"{parsed.scheme}://{parsed.netloc}"
        if api_origin not in audience_list:
            audience_list.append(api_origin)
        if api_origin not in issuer_list:
            issuer_list.append(api_origin)

    # Create token verifier for upstream token validation
    # When jwks_uri not set: passthrough (no JWKS call; Aries returns 401 on bad tokens)
    # When jwks_uri set: JWT verification via JWKS
    if not config.oauth.jwks_uri:
        token_verifier = PassthroughTokenVerifier()
        logger.info(
            "OAuth upstream token verification: passthrough (no JWKS; Aries validates on tool calls)"
        )
    else:
        verifier_cls = (
            AriesJWTVerifier
            if config.oauth.accept_pre_registered_client_ids
            else JWTVerifier
        )
        token_verifier_kwargs: dict = {
            "jwks_uri": config.oauth.jwks_uri,
            "issuer": issuer_list[0] if len(issuer_list) == 1 else (issuer_list or None),
            "audience": audience_list[0] if len(audience_list) == 1 else (audience_list or None),
        }
        token_verifier = verifier_cls(**token_verifier_kwargs)

    # Determine base_url and redirect_path
    if config.oauth.redirect_uri:
        # Parse redirect_uri into base_url and redirect_path
        from urllib.parse import urlparse
        parsed = urlparse(config.oauth.redirect_uri)
        base_url = f"{parsed.scheme}://{parsed.netloc}"
        redirect_path = parsed.path or "/auth/callback"
    else:
        # Fall back to existing approach
        base_url = config.oauth.base_url
        redirect_path = config.oauth.redirect_path

    # Create OAuth Proxy.
    # Note: upstream_client_id can be empty when using pre-registered client IDs
    # (all clients must be pre-registered and use their own client_id)
    from internal.transport.mcp.auth import AriesOAuthProxy

    oauth_proxy_kwargs = dict(
        upstream_authorization_endpoint=config.oauth.upstream_authorization_endpoint,
        upstream_token_endpoint=config.oauth.upstream_token_endpoint,
        upstream_client_id=config.oauth.upstream_client_id or "",
        upstream_client_secret=config.oauth.upstream_client_secret or "",
        token_verifier=token_verifier,
        base_url=base_url,
        redirect_path=redirect_path,
        forward_pkce=config.oauth.forward_pkce,
        client_storage=client_storage,
        require_authorization_consent=config.oauth.require_consent,
        # Security control - must never be None. None means "allow any redirect URI",
        # which lets anyone holding a valid pre-registered client_id harvest a victim's
        # authorization code at a callback of their choosing (PKCE does not stop it, as
        # the attacker picks the verifier). See OAuthConfig.allowed_client_redirect_uris.
        allowed_client_redirect_uris=config.oauth.allowed_client_redirect_uri_patterns,
    )

    logger.info(
        "oauth_mode",
        mode="service_key" if config.oauth.uses_service_key else "pre_registered",
    )

    # AriesOAuthProxy in both modes: it also runs the Aries identity step
    # (GET /v1/users/me -> backend_id) after sign-in, which the plain OAuthProxy skips.
    auth = AriesOAuthProxy(
        **oauth_proxy_kwargs,
        accept_pre_registered_client_ids=config.oauth.accept_pre_registered_client_ids,
    )

    return auth


def _mongo_targets() -> dict[str, AsyncMongoClient]:
    """The MongoDB clients this process depends on, keyed by health-check name."""
    from internal.infra.mongo import get_mongo_pool
    from internal.infra.mongo.watchdog import AUDIT, OAUTH

    targets: dict[str, AsyncMongoClient] = {}
    pool = get_mongo_pool()
    if pool is not None:
        targets[AUDIT] = pool.client
    oauth_client = get_oauth_mongo_client()
    if oauth_client is not None:
        targets[OAUTH] = oauth_client
    return targets


@asynccontextmanager
async def _lifespan(server: FastMCP):
    """FastMCP lifespan: connect MongoDB (audit + OAuth) and S3 WORM on startup, disconnect on shutdown.

    Startup blocks until MongoDB answers (with retries); if it stays unreachable the
    process exits so the orchestrator restarts it. A watchdog repeats that check
    while running. See internal/infra/mongo/watchdog.py.
    """
    from internal.infra.mongo import connect_mongo, disconnect_mongo, ensure_indexes
    from internal.infra.mongo.watchdog import AUDIT, run_watchdog, startup_gate
    from internal.infra.s3 import connect_s3_worm, disconnect_s3_worm

    mongo_cfg = get_config().mongodb

    async def _on_healthy(healthy: set[str]) -> None:
        if AUDIT in healthy:
            await ensure_indexes()

    watchdog_task: asyncio.Task | None = None
    try:
        await connect_mongo()
        await connect_s3_worm()
        targets = _mongo_targets()
        # MONGODB_URI is set but no pool exists: the client could not be created
        # (malformed URI, or anything transient pymongo raises at construction).
        unavailable = (
            {AUDIT: "audit MongoDB client could not be created"}
            if mongo_cfg.uri and AUDIT not in targets
            else None
        )
        await startup_gate(
            targets,
            delays=mongo_cfg.reconnect_delays_s,
            restart_on_unreachable=mongo_cfg.restart_on_unreachable,
            on_healthy=_on_healthy,
            unavailable=unavailable,
        )
        watchdog_task = asyncio.create_task(
            run_watchdog(
                targets,
                interval_s=mongo_cfg.watchdog_interval_s,
                delays=mongo_cfg.reconnect_delays_s,
                restart_on_unreachable=mongo_cfg.restart_on_unreachable,
                on_healthy=_on_healthy,
            )
        )
        yield
    finally:
        if watchdog_task is not None:
            watchdog_task.cancel()
            try:
                await watchdog_task
            except (asyncio.CancelledError, Exception):
                pass
        await disconnect_s3_worm()
        await disconnect_mongo()
        await _disconnect_oauth_mongo()


async def _disconnect_oauth_mongo() -> None:
    """Gracefully close the OAuth MongoDB client on shutdown."""
    client = get_oauth_mongo_client()
    if client is None:
        return
    try:
        await client.aclose()
        logger.info("OAuth MongoDB disconnected")
    except Exception as exc:
        logger.warning("Error closing OAuth MongoDB connection", error=str(exc))


def _create_mcp_server() -> FastMCP:
    """Create and configure the FastMCP server instance.
    
    Returns:
        Configured FastMCP instance with optional OAuth authentication.
    """
    config = get_config()
    auth = _create_oauth_auth()
    
    # Create FastMCP instance with optional auth
    server = FastMCP(
        name="Aries MCP Server",
        version=SERVER_VERSION,
        instructions=build_server_instructions(
            trading=config.server.trading_tools_enabled,
            prediction=config.server.primary_prediction_tools_enabled,
        ),
        website_url=SERVER_WEBSITE_URL,
        icons=SERVER_ICONS,
        on_duplicate="error",
        auth=auth,
        lifespan=_lifespan,
    )
    
    return server


# Create FastMCP instance
mcp = _create_mcp_server()


@mcp.custom_route("/health", methods=["GET"])
async def health_check(request: Request) -> JSONResponse:
    """Health check with dependency status.

    Every MongoDB this process depends on (audit + OAuth) is always listed, as
    "connected", "disconnected", "disabled" (client could not be created) or
    "not_configured". Any "disconnected" or "disabled" one makes the response
    "degraded" with HTTP 503.
    """
    from internal.infra.mongo.watchdog import AUDIT, OAUTH, ping_all, restart_requested

    config = get_config()
    targets = _mongo_targets()
    failed = await ping_all(targets, timeout_s=_HEALTH_PING_TIMEOUT_S)

    dependencies: dict[str, str] = {}
    if AUDIT in targets:
        dependencies[AUDIT] = "disconnected" if AUDIT in failed else "connected"
    elif config.mongodb.uri:
        dependencies[AUDIT] = "disabled"
    else:
        dependencies[AUDIT] = "not_configured"

    if OAUTH in targets:
        dependencies[OAUTH] = "disconnected" if OAUTH in failed else "connected"
    else:
        dependencies[OAUTH] = "not_configured"

    overall_healthy = not any(v in ("disconnected", "disabled") for v in dependencies.values())
    health: dict = {
        "status": "healthy" if overall_healthy else "degraded",
        "dependencies": dependencies,
    }
    if restart_requested():
        health["status"] = "restarting"
        overall_healthy = False

    return JSONResponse(health, status_code=200 if overall_healthy else 503)


@mcp.custom_route("/metrics", methods=["GET"])
async def prometheus_metrics(request: Request) -> Response:
    from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
    return Response(content=generate_latest(), media_type=CONTENT_TYPE_LATEST)


def _authorization_server_url(auth: object, base_url: str) -> str:
    """The issuer the OAuth provider advertises, so both metadata routes name one server.

    FastMCP's ``/.well-known/oauth-protected-resource/mcp`` and the
    authorization server metadata both use the provider's ``issuer_url``
    (``https://mcp.aries.com/``, with the trailing slash). Without a provider,
    normalize ``base_url`` the same way.
    """
    issuer = getattr(auth, "issuer_url", None)
    if issuer:
        return str(issuer)
    return str(AnyHttpUrl(base_url)) if base_url else base_url


@mcp.custom_route("/.well-known/oauth-protected-resource", methods=["GET", "OPTIONS"])
async def oauth_protected_resource(request: Request) -> JSONResponse:
    """Serve OAuth 2.0 Protected Resource Metadata (RFC 9728).

    Claude expects this at the root path without suffix.
    FastMCP serves it at /.well-known/oauth-protected-resource/mcp by default.
    """
    config = get_config()

    # Handle CORS preflight
    if request.method == "OPTIONS":
        return JSONResponse(
            {},
            headers={
                "Access-Control-Allow-Origin": "*",
                "Access-Control-Allow-Methods": "GET, OPTIONS",
                "Access-Control-Allow-Headers": "*",
            }
        )

    # Return protected resource metadata per RFC 9728
    return JSONResponse({
        "resource": f"{config.oauth.base_url}/mcp",
        "authorization_servers": [_authorization_server_url(mcp.auth, config.oauth.base_url)],
        "bearer_methods_supported": ["header"],
    })


# A sentence ends at a period followed by whitespace, unless the period closes an
# abbreviation the tool descriptions use ("U.S. Treasury", "(e.g. ...)").
_SENTENCE_END = re.compile(r"(?<!U\.S)(?<!e\.g)(?<!i\.e)(?<!\bvs)\.\s")


def _summary(description: str | None) -> str:
    """First sentence of a tool description, for the manifest's tool list."""
    first_line = (description or "").strip().split("\n", 1)[0]
    sentence = _SENTENCE_END.split(first_line, maxsplit=1)[0].rstrip(".")
    return f"{sentence}." if sentence else ""


async def _manifest_tools() -> list[dict[str, str]]:
    """Every tool this server exposes right now, so the manifest never goes stale."""
    tools = await mcp.list_tools()
    return [
        {"name": tool.name, "description": _summary(tool.description)}
        for tool in sorted(tools, key=lambda tool: tool.name)
    ]


@mcp.custom_route("/.well-known/mcp/manifest.json", methods=["GET"])
async def mcp_manifest(request: Request) -> JSONResponse:
    """Serve the MCP Registry manifest for tool discovery.

    This endpoint provides metadata about the server for MCP Registry
    listing and client discovery, following the pattern used by
    alpacahq/alpaca-mcp-server. The metadata comes from the manifest file;
    the tool list is built from the registered tools on each request.
    """
    try:
        if MANIFEST_PATH.exists():
            with open(MANIFEST_PATH, "r") as f:
                manifest = json.load(f)
            manifest["tools"] = await _manifest_tools()
            return JSONResponse(manifest)
        else:
            logger.warning("MCP manifest file not found", path=str(MANIFEST_PATH))
            return JSONResponse(
                {"error": "Manifest not found"},
                status_code=404
            )
    except json.JSONDecodeError as e:
        logger.error("Failed to parse MCP manifest", error=str(e))
        return JSONResponse(
            {"error": "Invalid manifest format"},
            status_code=500
        )
    except Exception as e:
        logger.error("Failed to serve MCP manifest", error=str(e))
        return JSONResponse(
            {"error": "Internal server error"},
            status_code=500
        )


@mcp.custom_route("/.well-known/glama.json", methods=["GET"])
@mcp.custom_route("/mcp/.well-known/glama.json", methods=["GET"])
async def glama_claim(request: Request) -> JSONResponse:
    """Serve the Glama ownership claim for this connector.

    Glama (glama.ai) checks who owns the listed connector by fetching this JSON
    from the endpoint (/mcp/.well-known/glama.json) or from the hosting domain
    (/.well-known/glama.json). It must be public, with no auth and no redirect.
    Custom routes sit outside the bearer check, which covers only the exact /mcp
    route. The claim token is tied to the Aries Glama account and is not a secret.
    """
    try:
        return JSONResponse(json.loads(GLAMA_CLAIM_PATH.read_text()))
    except FileNotFoundError:
        logger.warning("Glama claim file not found", path=str(GLAMA_CLAIM_PATH))
        return JSONResponse({"error": "Not found"}, status_code=404)


@mcp.custom_route("/.well-known/openai-apps-challenge", methods=["GET"])
async def openai_apps_challenge(request: Request) -> Response:
    """Serve OpenAI's plugin domain verification token.

    OpenAI's submission portal checks domain ownership by fetching
    https://<host>/.well-known/openai-apps-challenge and expects the exact token
    as plain text, not JSON. It must be public, with no auth and no redirect, as
    custom routes are. The token comes from OPENAI_APPS_CHALLENGE_TOKEN; it is
    public by design. Unset, the route returns 404.
    """
    token = get_config().server.openai_apps_challenge_token.strip()
    if not token:
        return PlainTextResponse("Not found", status_code=404)
    return PlainTextResponse(token)


@mcp.custom_route("/static/{path:path}", methods=["GET"])
async def serve_static(request: Request) -> Response:
    """Serve static files (fonts, etc.)."""
    path = request.path_params.get("path", "")
    
    # Security: prevent directory traversal
    if ".." in path or path.startswith("/"):
        return Response(status_code=404)
    
    file_path = _STATIC_DIR / path
    
    if not file_path.exists() or not file_path.is_file():
        return Response(status_code=404)
    
    # Ensure the resolved path is within static directory
    try:
        file_path.resolve().relative_to(_STATIC_DIR.resolve())
    except ValueError:
        return Response(status_code=404)
    
    # Determine content type based on extension
    content_types = {
        ".woff2": "font/woff2",
        ".woff": "font/woff",
        ".ttf": "font/ttf",
        ".otf": "font/otf",
        ".css": "text/css",
        ".js": "application/javascript",
        ".json": "application/json",
        ".png": "image/png",
        ".svg": "image/svg+xml",
    }
    suffix = file_path.suffix.lower()
    media_type = content_types.get(suffix, "application/octet-stream")
    
    return FileResponse(
        file_path,
        media_type=media_type,
        headers={
            "Cache-Control": "public, max-age=31536000, immutable",
            "Access-Control-Allow-Origin": "*",
        }
    )


def get_mcp_server() -> FastMCP:
    """Get the FastMCP server instance."""
    return mcp
