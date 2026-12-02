"""Configuration for MCP Server.

Uses pydantic-settings for environment variable management with .env file support.
"""

from typing import Dict, Optional

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class ServerConfig(BaseSettings):
    """MCP Server configuration."""
    
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")
    
    host: str = Field(default="0.0.0.0", validation_alias="MCP_SERVER_HOST")
    port: int = Field(default=8001, validation_alias="MCP_SERVER_PORT")
    stateless_http: bool = Field(default=True, validation_alias="MCP_STATELESS_HTTP")

    # The 20 primary prediction tools (see PRIMARY_PREDICTION_TOOL_NAMES in
    # `tools_prediction.py`). Disabled by default; when off they are hidden
    # from tools/list and uncallable.
    primary_prediction_tools_enabled: bool = Field(
        default=False, validation_alias="PRIMARY_PREDICTION_TOOLS_ENABLED"
    )

    # The order tools (see TRADING_TOOL_NAMES in `tools_orders.py`): preview,
    # place, change and cancel, stock and prediction. On by default. Turn off for
    # a deployment that must not trade, such as the ChatGPT plugin: OpenAI's
    # plugin guidelines (5.2.b) ban executing investment trades. When off they
    # are hidden from tools/list and uncallable, and the server instructions
    # drop the trading wording.
    trading_tools_enabled: bool = Field(
        default=True, validation_alias="TRADING_TOOLS_ENABLED"
    )

    # The domain verification token OpenAI's plugin submission portal issues,
    # served as plain text at /.well-known/openai-apps-challenge. It is public by
    # design, not a secret. Empty (the default) makes that route return 404.
    openai_apps_challenge_token: str = Field(
        default="", validation_alias="OPENAI_APPS_CHALLENGE_TOKEN"
    )

    # Read once at startup by schema_slim.py. Off (the default) publishes the
    # full registry descriptions and schemas unchanged; on applies the whole
    # compaction pass to every registered tool.
    compact_tool_descriptions_enabled: bool = Field(
        default=False, validation_alias="MCP_COMPACT_TOOL_DESCRIPTIONS_ENABLED",
    )

    # Plan 41/23 M7 (owner decision D4): RSI, EMA and MACD pad their warm-up to 150 bars.
    # Off by default; the owner turns it on after the staging probe (converged_diff).
    indicator_long_warmup_enabled: bool = Field(
        default=False, validation_alias="INDICATOR_LONG_WARMUP_ENABLED",
    )

    # Plan 41/26 C3b (owner decision D26-2): a zero screen with two or more clauses
    # counts each top-level clause alone (at most three screener calls) and lists
    # the counts in the title. Off by default; the owner turns it on after the
    # staging runbook shows the probe calls are acceptable.
    screener_zero_probes_enabled: bool = Field(
        default=False, validation_alias="SCREENER_ZERO_PROBES_ENABLED",
    )


class FinanceAPIConfig(BaseSettings):
    """Finance.dev API configuration."""
    
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")
    
    base_url: str = Field(default="https://api.aries.com", validation_alias="FINANCE_API_BASE_URL")


class HTTPDefaultHeadersConfig(BaseSettings):
    """Immutable default headers for outgoing HTTP requests."""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore", frozen=True)

    user_agent: str = Field(
        default=(
            "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/135.0.0.0 Safari/537.36"
        ),
        frozen=True
    )
    accept: str = Field(default="application/json", frozen=True)
    accept_language: str = Field(default="en-US,en;q=0.9", frozen=True)
    cache_control: str = Field(default="no-cache", frozen=True)
    pragma: str = Field(default="no-cache", frozen=True)

    def to_dict(self) -> Dict[str, str]:
        """Return headers as a dict suitable for httpx."""
        return {
            "User-Agent": self.user_agent,
            "Accept": self.accept,
            "Accept-Language": self.accept_language,
            "Cache-Control": self.cache_control,
            "Pragma": self.pragma,
        }


class HTTPClientConfig(BaseSettings):
    """HTTP client configuration for connection pooling."""
    
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")
    
    timeout: float = Field(default=30.0, validation_alias="ARIES_HTTP_TIMEOUT")
    max_keepalive: int = Field(default=10, validation_alias="ARIES_HTTP_MAX_KEEPALIVE")
    max_connections: int = Field(default=20, validation_alias="ARIES_HTTP_MAX_CONNECTIONS")
    pool_size: int = Field(default=1000, validation_alias="MCP_CLIENT_POOL_SIZE")
    pool_cleanup_interval: int = Field(default=1800, validation_alias="MCP_POOL_CLEANUP_INTERVAL")
    
    # Static header identifying this MCP server in outgoing requests (not configurable)
    request_source: str = Field(default="public-mcp-server", frozen=True)


class ObservabilityConfig(BaseSettings):
    """Observability configuration."""
    
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")
    
    log_level: str = Field(default="INFO", validation_alias="LOG_LEVEL")


# search_web disabled — Tavily config had no other consumer.
# class TavilyConfig(BaseSettings):
#     """Tavily API configuration."""
#
#     model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")
#
#     api_key: Optional[str] = Field(default=None, validation_alias="TAVILY_API_KEY")


class OAuthConfig(BaseSettings):
    """OAuth 2.1 configuration for FastMCP authentication.
    
    Uses OAuthProxy pattern to bridge MCP's DCR expectations to traditional OAuth providers.
    Supports JWT token validation via JWKS endpoint.
    """
    
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")
    
    # Enable/disable OAuth authentication
    enabled: bool = Field(default=False, validation_alias="OAUTH_ENABLED")
    
    # Public URL of the MCP server (e.g., https://domain.com/mcp)
    base_url: Optional[str] = Field(default=None, validation_alias="OAUTH_BASE_URL")

    # Full redirect URI (alternative to base_url + redirect_path)
    # If set, this takes precedence over base_url + redirect_path
    redirect_uri: Optional[str] = Field(default=None, validation_alias="OAUTH_REDIRECT_URI")

    # Upstream OAuth provider endpoints
    upstream_authorization_endpoint: Optional[str] = Field(
        default=None, 
        validation_alias="OAUTH_UPSTREAM_AUTHORIZATION_ENDPOINT"
    )
    upstream_token_endpoint: Optional[str] = Field(
        default=None, 
        validation_alias="OAUTH_UPSTREAM_TOKEN_ENDPOINT"
    )
    
    # OAuth client credentials (from your OAuth provider)
    upstream_client_id: Optional[str] = Field(
        default=None, 
        validation_alias="OAUTH_UPSTREAM_CLIENT_ID"
    )
    upstream_client_secret: Optional[str] = Field(
        default=None, 
        validation_alias="OAUTH_UPSTREAM_CLIENT_SECRET"
    )
    
    # JWT validation settings
    jwks_uri: Optional[str] = Field(
        default=None, 
        validation_alias="OAUTH_JWKS_URI"
    )
    issuer: Optional[str] = Field(
        default=None, 
        validation_alias="OAUTH_ISSUER"
    )
    audience: Optional[str] = Field(
        default=None, 
        validation_alias="OAUTH_AUDIENCE"
    )
    # Additional audiences to accept (comma-separated). Use when tokens have aud
    # different from OAUTH_AUDIENCE (e.g. pre-registered client_ids, API URL).
    additional_audiences: Optional[str] = Field(
        default=None,
        validation_alias="OAUTH_ADDITIONAL_AUDIENCES",
    )
    
    # OAuth callback path (default: /auth/callback)
    redirect_path: str = Field(
        default="/auth/callback", 
        validation_alias="OAUTH_REDIRECT_PATH"
    )
    
    # PKCE forwarding (should be True for OAuth 2.1 compliance)
    forward_pkce: bool = Field(
        default=True, 
        validation_alias="OAUTH_FORWARD_PKCE"
    )

    # Pre-registered client IDs (bring your own client_id from Aries)
    # When True, unknown client_ids are auto-registered and passed through to
    # Aries as the upstream client (PKCE-only). Aries validates client_id at auth time.
    accept_pre_registered_client_ids: bool = Field(
        default=False,
        validation_alias="OAUTH_ACCEPT_PRE_REGISTERED_CLIENT_IDS",
    )

    @property
    def uses_service_key(self) -> bool:
        """True when the service signs users in with its own client key.

        One client (OAUTH_UPSTREAM_CLIENT_ID) serves every MCP user, the way TradingView
        signs in with its registered key. It is a public client: PKCE, no secret.
        No per-user client_id is collected and none is passed through.
        """
        return bool(self.upstream_client_id) and not self.accept_pre_registered_client_ids

    # Whether to show the consent interstitial before redirecting to the upstream IdP.
    # Set to true only if an explicit per-client approval screen is required.
    require_consent: bool = Field(
        default=False,
        validation_alias="OAUTH_REQUIRE_CONSENT",
    )

    # MCP-issued access token lifetime (seconds). Long-lived so MCP clients
    # never see expiry — server auto-refreshes upstream Cognito access tokens
    # transparently via FastMCP's load_access_token flow on each request.
    # Default = 1 year (matches Cognito refresh token TTL).
    mcp_access_token_lifetime_seconds: int = Field(
        default=60 * 60 * 24 * 365,
        validation_alias="OAUTH_MCP_ACCESS_TOKEN_LIFETIME_SECONDS",
    )

    # MCP-issued refresh token lifetime (seconds). Default = 1 year, matching the
    # upstream Cognito refresh-token TTL.
    #
    # This MUST be long enough to bridge idle gaps between uses. The MCP access
    # token is a reference JWT whose validity the SDK re-checks against the *real*
    # upstream (Cognito) access-token expiry (~55 min) on every request, so in
    # practice the client falls back to the refresh grant frequently rather than
    # riding the long access-token lifetime. If the refresh token (or its backing
    # state) expires while the connector is merely idle, exchange_refresh_token
    # rejects it (invalid_grant) and the client is forced into a full
    # re-authentication -- i.e. the connector "disconnects". Keep this aligned with
    # the access-token lifetime and the upstream refresh TTL. (Previously 1 week,
    # which capped every connection at 1 week of inactivity.)
    mcp_refresh_token_lifetime_seconds: int = Field(
        default=60 * 60 * 24 * 365,
        validation_alias="OAUTH_MCP_REFRESH_TOKEN_LIFETIME_SECONDS",
    )

    # HTTP timeout (seconds) for outbound calls to the upstream IdP token endpoint.
    http_timeout_seconds: int = Field(
        default=30,
        validation_alias="OAUTH_HTTP_TIMEOUT_SECONDS",
    )

    # Lifetime (seconds) of the authorization codes this proxy issues to MCP clients.
    # Codes are single-use; keep this short (RFC 6749 recommends 10 minutes maximum).
    auth_code_expiry_seconds: int = Field(
        default=5 * 60,
        validation_alias="OAUTH_AUTH_CODE_EXPIRY_SECONDS",
    )

    # Fallback upstream access-token lifetime (seconds), used when the IdP omits
    # expires_in from its token response. Should match the real Cognito app-client
    # setting; too high means the proxy treats an already-expired upstream token as
    # live and tool calls 401 until it refreshes.
    upstream_access_token_seconds: int = Field(
        default=60 * 55,
        validation_alias="OAUTH_UPSTREAM_ACCESS_TOKEN_SECONDS",
    )

    # Lifetime (seconds) of an in-flight OAuth authorization transaction.
    #
    # DO NOT CHANGE without checking the library first. This is not a free-form
    # setting: it must equal the TTL FastMCP's OAuthProxy hardcodes when it stores
    # the transaction (oauth_proxy/proxy.py: `ttl=15 * 60`). The value is used to
    # derive a claimed transaction's *remaining* lifetime when re-storing it after a
    # failed IdP exchange, so a mismatch silently corrupts that calculation — too
    # low expires retries early, too high writes a TTL past the original expiry.
    # There is no runtime check; the library does not export the constant.
    transaction_lifetime_seconds: int = Field(
        default=15 * 60,
        validation_alias="OAUTH_TRANSACTION_LIFETIME_SECONDS",
    )

    # Stand-in redirect_uri for synthesized (non-DCR) clients. ProxyDCRClient requires
    # a non-empty redirect_uris list, but a client that skipped DCR never told us its
    # real callback, so nothing is validated against this value — the allowlist below
    # is what actually gates where the browser may be sent.
    placeholder_redirect_uri: str = Field(
        default="http://localhost",
        validation_alias="OAUTH_PLACEHOLDER_REDIRECT_URI",
    )

    # Comma-separated allowlist of redirect URI patterns MCP clients may use.
    #
    # This is a SECURITY control, not a convenience setting. It is the only thing
    # stopping an attacker who knows any valid pre-registered Aries client_id
    # from starting /authorize with their own callback and PKCE challenge, having a
    # victim authenticate, and receiving the victim's authorization code. PKCE does
    # not help there: the attacker chose the verifier. The allowlist is enforced in
    # three places — ProxyDCRClient.validate_redirect_uri at /authorize,
    # _validate_client_redirect_uri before the IdP callback 302, and register_client
    # during DCR.
    #
    # Patterns support wildcards (fastmcp.server.auth.redirect_validation):
    # host matching is exact apart from a leading "*." subdomain wildcard, ports may
    # be "*", and paths use fnmatch. URIs carrying userinfo or dot-segments are
    # rejected outright, so "http://localhost@evil.com/cb" cannot match a loopback
    # pattern. Loopback wildcards follow RFC 8252 section 7.3 (dynamic client ports).
    #
    # An empty value means NO redirect URI is accepted and every authorization fails
    # closed. Leaving this unset is not an option: the underlying library treats None
    # as "allow any", which is the vulnerability described above.
    allowed_client_redirect_uris: str = Field(
        default=(
            "https://claude.ai/api/mcp/*,"
            "https://claude.com/api/mcp/*,"
            "http://localhost:*,"
            "http://127.0.0.1:*"
        ),
        validation_alias="OAUTH_ALLOWED_CLIENT_REDIRECT_URIS",
    )

    @property
    def allowed_client_redirect_uri_patterns(self) -> list[str]:
        """Parsed allowlist. Never None — None would mean "allow any" to the library."""
        return [
            pattern.strip()
            for pattern in self.allowed_client_redirect_uris.split(",")
            if pattern.strip()
        ]

    # OAuth storage backend: "memory" or "mongodb"
    # memory: In-memory storage (data lost on restart, not suitable for multi-replica)
    # mongodb: MongoDB storage (persistent, suitable for production/multi-replica)
    storage_backend: str = Field(
        default="memory",
        validation_alias="OAUTH_STORAGE_BACKEND",
    )

    # MongoDB connection URL (required when storage_backend="mongodb")
    # Example: mongodb://localhost:27017 or mongodb+srv://user:pass@cluster.mongodb.net
    mongodb_uri: Optional[str] = Field(
        default=None,
        validation_alias="MONGODB_URI",
    )

    # MongoDB database name for OAuth storage
    mongodb_database: str = Field(
        default="mcp_oauth",
        validation_alias="OAUTH_MONGODB_DATABASE",
    )

    # MongoDB collection name for OAuth storage
    mongodb_collection: str = Field(
        default="oauth_state",
        validation_alias="OAUTH_MONGODB_COLLECTION",
    )

    # MongoDB connection tuning for OAuth storage.
    # Separate env vars so OAuth storage can be tuned independently from audit MongoDB.
    mongodb_connect_timeout_ms: int = Field(
        default=5000, validation_alias="OAUTH_MONGODB_CONNECT_TIMEOUT_MS"
    )
    mongodb_server_selection_timeout_ms: int = Field(
        default=5000, validation_alias="OAUTH_MONGODB_SERVER_SELECTION_TIMEOUT_MS"
    )
    mongodb_socket_timeout_ms: int = Field(
        default=5000, validation_alias="OAUTH_MONGODB_SOCKET_TIMEOUT_MS"
    )
    mongodb_min_pool_size: int = Field(
        default=5, validation_alias="OAUTH_MONGODB_MIN_POOL_SIZE"
    )
    mongodb_max_pool_size: int = Field(
        default=50, validation_alias="OAUTH_MONGODB_MAX_POOL_SIZE"
    )
    mongodb_max_idle_time_ms: int = Field(
        default=60000, validation_alias="OAUTH_MONGODB_MAX_IDLE_TIME_MS"
    )


class S3WORMConfig(BaseSettings):
    """S3 WORM bucket configuration for compliance archival (SEC Rule 17a-4 / FINRA Rule 4511).

    Set S3_WORM_ENABLED=false to disable archival (e.g. local development).
    In production, S3_WORM_ENABLED must be true and S3_WORM_BUCKET_NAME must be set.
    """

    # hide_input_in_errors: a rejected S3_WORM_ROLE_ARN lands in pod logs and
    # crash-loop events; the error names the expected shape instead of echoing
    # the value.
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore", hide_input_in_errors=True
    )

    enabled: bool = Field(default=False, validation_alias="S3_WORM_ENABLED")
    bucket_name: str = Field(default="", validation_alias="S3_WORM_BUCKET_NAME")
    region: str = Field(default="us-east-1", validation_alias="S3_WORM_REGION")
    # Key prefix -- frozen so it cannot be changed by environment
    prefix: str = Field(default="aries-ai/public-mcp-server-svc", frozen=True)
    # Leave unset (None) when using EKS Pod Identity / IRSA — the pod's own
    # IAM role supplies credentials.  Only set for cross-account role assumption.
    role_arn: Optional[str] = Field(default=None, validation_alias="S3_WORM_ROLE_ARN")

    @field_validator("role_arn", mode="before")
    @classmethod
    def _normalise_role_arn(cls, v: Optional[str]) -> Optional[str]:
        if v is None or (isinstance(v, str) and v.strip() == ""):
            return None
        v = v.strip()
        # Fail fast rather than fall back: a bucket ARN (or any non-role ARN)
        # here is a misconfiguration, and silently using the ambient credential
        # chain made it indistinguishable from "not configured". The literal
        # `arn:aws:iam::` prefix is deliberate (no other partitions).
        if not (v.startswith("arn:aws:iam::") and ":role/" in v):
            raise ValueError(
                "S3_WORM_ROLE_ARN must be an IAM role ARN of the form "
                "arn:aws:iam::<account-id>:role/<name>, or be left unset to use "
                "the pod's own IAM (Pod Identity / IRSA) credentials"
            )
        return v

    max_retries: int = Field(default=3, validation_alias="S3_WORM_MAX_RETRIES")
    retry_base_delay: float = Field(default=0.1, validation_alias="S3_WORM_RETRY_BASE_DELAY")
    retention_years: int = Field(default=6, validation_alias="S3_WORM_RETENTION_YEARS")


class AlphaVantageConfig(BaseSettings):
    """Alpha Vantage API configuration (e.g. for company overview / CIK lookup)."""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    api_key: Optional[str] = Field(default=None, validation_alias="ALPHA_VANTAGE_API_KEY")
    base_url: str = Field(
        default="https://www.alphavantage.co/query", validation_alias="ALPHA_VANTAGE_BASE_URL",
    )


class MongoDBConfig(BaseSettings):
    """MongoDB configuration for tool-call audit logging."""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    uri: Optional[str] = Field(default=None, validation_alias="MONGODB_URI")
    database_name: str = Field(default="aries-mcp-server", validation_alias="MONGODB_NAME")
    collection_name: str = Field(default="tool_calls", validation_alias="MONGO_COLLECTION_NAME")
    min_pool_size: int = Field(default=30, validation_alias="MONGO_MIN_POOL_SIZE")
    max_pool_size: int = Field(default=150, validation_alias="MONGO_MAX_POOL_SIZE")
    max_idle_time_ms: int = Field(default=60000, validation_alias="MONGO_MAX_IDLE_TIME_MS")
    connect_timeout_ms: int = Field(default=5000, validation_alias="MONGO_CONNECT_TIMEOUT_MS")
    server_selection_timeout_ms: int = Field(
        default=5000, validation_alias="MONGO_SERVER_SELECTION_TIMEOUT_MS"
    )
    max_concurrent_operations: int = Field(default=100, validation_alias="MONGO_MAX_CONCURRENT_OPS")
    max_concurrent_scale: int = Field(default=500, validation_alias="MONGO_MAX_CONCURRENT_SCALE")
    max_retries: int = Field(default=3, validation_alias="MONGO_MAX_RETRIES")
    retry_base_delay: float = Field(default=0.1, validation_alias="MONGO_RETRY_BASE_DELAY")

    # Connectivity watchdog (internal/infra/mongo/watchdog.py). Applies to both the
    # audit and the OAuth MongoDB clients. After a failed ping, retry once after
    # each delay; if MongoDB is still unreachable, exit non-zero so the
    # orchestrator restarts the pod. JSON list in env, e.g. MONGO_RECONNECT_DELAYS_S=[5,10,15]
    restart_on_unreachable: bool = Field(
        default=True, validation_alias="MONGO_RESTART_ON_UNREACHABLE"
    )
    reconnect_delays_s: list[float] = Field(
        default=[5.0, 10.0, 15.0], validation_alias="MONGO_RECONNECT_DELAYS_S"
    )
    watchdog_interval_s: float = Field(default=15.0, validation_alias="MONGO_WATCHDOG_INTERVAL_S")


class Config(BaseSettings):
    """Main configuration aggregating all sub-configs."""
    
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")
    
    server: ServerConfig = Field(default_factory=ServerConfig)
    finance_api: FinanceAPIConfig = Field(default_factory=FinanceAPIConfig)
    http_client: HTTPClientConfig = Field(default_factory=HTTPClientConfig)
    http_default_headers: HTTPDefaultHeadersConfig = Field(default_factory=HTTPDefaultHeadersConfig)
    observability: ObservabilityConfig = Field(default_factory=ObservabilityConfig)
    # search_web disabled.
    # tavily: TavilyConfig = Field(default_factory=TavilyConfig)
    oauth: OAuthConfig = Field(default_factory=OAuthConfig)
    mongodb: MongoDBConfig = Field(default_factory=MongoDBConfig)
    s3_worm: S3WORMConfig = Field(default_factory=S3WORMConfig)
    alpha_vantage: AlphaVantageConfig = Field(default_factory=AlphaVantageConfig)


def load_config() -> Config:
    """Load configuration from environment variables."""
    return Config()


# Singleton config instance
_config: Optional[Config] = None


def get_config() -> Config:
    """Get the singleton config instance."""
    global _config
    if _config is None:
        _config = load_config()
    return _config

