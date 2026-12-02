"""ToolCallTrackingMiddleware -- fire-and-forget MongoDB audit logging.

Every tools/call request flows through on_call_tool().  The middleware:

  1. Clears stale HttpCallMetadata from any previous request in this coroutine.
  2. Snapshots request context (bearer token, account/user IDs, session IDs)
     from the FastMCP auth context and incoming HTTP headers.
  3. Records started_at, calls the tool, records ended_at.
  4. In the finally block fires an asyncio background task (_track_in_background)
     so the write path is completely off the hot path and never delays the
     response to the client.

The background task reads HttpCallMetadata (populated by api_request() in
tools_common.py) and delegates to tracker.track_tool_call() which builds the
full 25-field document and schedules the MongoDB insert.
"""

import asyncio
import hashlib
import html as html_mod
import json
import os
import re
import secrets
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional
from urllib.parse import urlencode
import uuid

from fastmcp.server.auth.oauth_proxy.ui import create_error_html
from fastmcp.server.middleware import Middleware, MiddlewareContext
from key_value.shared.errors.store import StoreConnectionError, StoreSetupError
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import (
    FileResponse,
    HTMLResponse,
    JSONResponse,
    PlainTextResponse,
    RedirectResponse,
    Response,
)
from starlette.types import ASGIApp

from internal.infra.finance_api.http_context import (
    clear_http_metadata,
    clear_tool_provenance,
    get_http_metadata,
    get_tool_provenance,
    reset_correlation_ids,
    set_correlation_ids,
    start_tool_provenance,
)
from internal.infra.mongo import tracker
from internal.infra.s3.archiver import ToolCallRecord, archive_tool_call
from internal.infra.observability import get_logger
from internal.infra.observability.metrics import (
    OAUTH_STORAGE_ERRORS_TOTAL,
    TOOL_CALL_DURATION,
    TOOL_CALLS_TOTAL,
)
from internal.transport.mcp.auth.client_mapping import (
    async_get_aries_client_id,
    async_set_aries_client_id,
    flow_aries_client_id,
)
from internal.transport.mcp.auth.backend_id_mapping import async_get_backend_id

logger = get_logger(__name__)

# Keep background task references to prevent garbage collection
_background_tasks: set = set()

# ---------------------------------------------------------------------------
# Client ID prompt (intercepts /authorize to collect real Aries client_id)
# ---------------------------------------------------------------------------

_MAX_CLIENT_ID_LENGTH = 256
_MIN_CLIENT_ID_LENGTH = 3

# Strict allowlist: letters, digits, hyphens, underscores, dots only.
# Blocks angle brackets (XSS), ampersand/equals (URL injection),
# dollar signs (NoSQL operators), newlines (log injection), spaces, etc.
_CLIENT_ID_PATTERN = re.compile(r'^[a-zA-Z0-9_\-\.]+$')

# DCR-generated client_ids are UUIDs (the MCP SDK's dynamic registration).
# Real Aries client_ids are dot-delimited (e.g. "ar-….<b64>.<b64>") and
# never match this — only UUID-shaped ids need the mapping form.
_DCR_CLIENT_ID_PATTERN = re.compile(
    r'^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$'
)

# The Aries client_id last used in this browser. The next /authorize from the
# same browser reuses it once it passes the check, so the page only shows when it
# is needed. Kept in the browser, never on the server: a shared client_id says
# nothing about who is connecting. Refreshed on every use.
_REMEMBERED_CLIENT_ID_COOKIE = "aries_mcp_client_id"
_REMEMBERED_CLIENT_ID_MAX_AGE_SECONDS = 365 * 24 * 60 * 60

_TEMPLATE_DIR = Path(__file__).parent / "templates"
_CLIENT_ID_PROMPT_HTML = (_TEMPLATE_DIR / "client_id_prompt.html").read_text()
_CLIENT_CENTER_URL = os.environ.get("ARIES_CLIENT_CENTER_URL", "https://app.aries.com/client-center")
_DOCS_URL = os.environ.get("ARIES_MCP_DOCS_URL", "https://finance.dev/mcp-server")

# Built React bundle for the client-ID page (Vite output, fixed filenames so the
# server never has to discover a content hash). Module-level so tests can point
# it at a tmp dir.
_STATIC_AUTHORIZE_DIR = Path(__file__).parent / "static" / "authorize"
_AUTHORIZE_ASSETS_PREFIX = "/authorize-assets/"
_AUTHORIZE_ASSETS = {
    "authorize.js": "text/javascript; charset=utf-8",
    "authorize.css": "text/css; charset=utf-8",
}


def _validate_client_id(value: str) -> str | None:
    """Return an error message if the client ID is invalid, else None."""
    if not value:
        return "Client ID is required."
    if len(value) < _MIN_CLIENT_ID_LENGTH:
        return "Client ID must be at least 3 characters."
    if len(value) > _MAX_CLIENT_ID_LENGTH:
        return f"Client ID must be at most {_MAX_CLIENT_ID_LENGTH} characters."
    if not _CLIENT_ID_PATTERN.match(value):
        return (
            "Client ID contains invalid characters. "
            "Only letters, numbers, hyphens (-), underscores (_), and dots (.) are allowed."
        )
    return None


def _is_shared_client_id(client_id: str) -> bool:
    """True for an MCP client_id that is not specific to one user.

    A DCR client_id (UUID) is minted per registration and a Aries id is the
    user's own. Anything else, e.g. a CIMD URL such as Claude.ai's
    https://claude.ai/oauth/mcp-oauth-client-metadata, names the MCP client
    software: every one of its users sends the same value.
    """
    return (
        not _DCR_CLIENT_ID_PATTERN.match(client_id)
        and _validate_client_id(client_id) is not None
    )


def _hidden_inputs(request: Any) -> str:
    """Echo every incoming OAuth query param back as an escaped hidden input.

    `_aries_cid` is excluded: the form's own text input supplies it, and
    re-emitting a rejected value would resubmit it unchanged.
    """
    return "\n      ".join(
        f'<input type="hidden" name="{html_mod.escape(key)}" '
        f'value="{html_mod.escape(value)}" />'
        for key, value in request.query_params.items()
        if key != "_aries_cid"
    )


def _render_client_id_form(request: Any, error: str = "", script_nonce: str = "") -> str:
    """Render the client ID prompt HTML, injecting hidden inputs and an optional error."""
    hidden_inputs = _hidden_inputs(request)
    server_error = ""
    if error:
        server_error = (
            '<div class="server-error" role="alert">'
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 20 20" fill="currentColor" '
            'style="flex-shrink:0;width:16px;height:16px;">'
            '<path fill-rule="evenodd" d="M18 10a8 8 0 1 1-16 0 8 8 0 0 1 16 0zm-8-5a.75.75 0 0 1 '
            '.75.75v4.5a.75.75 0 0 1-1.5 0v-4.5A.75.75 0 0 1 10 5zm0 10a1 1 0 1 0 0-2 1 1 0 0 0 0 2z" '
            'clip-rule="evenodd" /></svg>'
            f'<span>{html_mod.escape(error)}</span>'
            '</div>'
        )
    return (
        _CLIENT_ID_PROMPT_HTML
        .replace("{hidden_inputs}", hidden_inputs)
        .replace("{server_error}", server_error)
        .replace("{client_center_url}", html_mod.escape(_CLIENT_CENTER_URL))
        .replace("{docs_url}", html_mod.escape(_DOCS_URL))
        .replace("{script_nonce}", script_nonce)
    )


def _form_security_headers(script_nonce: str) -> dict[str, str]:
    """Security headers for the client-ID form page.

    Mirrors FastMCP's own auth-page policy (oauth_proxy/ui.py). `form-action`
    is deliberately omitted: Chrome enforces it across the entire redirect
    chain, and this form's submit legitimately ends in a cross-origin redirect
    to the upstream IdP. `style-src 'unsafe-inline'` is required by the inline
    <style> block and style="" attributes in the template; the inline <script>
    is allowed only via a per-response nonce.
    """
    return {
        "Content-Security-Policy": (
            "default-src 'none'; "
            "style-src 'unsafe-inline'; "
            f"script-src 'nonce-{script_nonce}'; "
            "img-src 'self' https: data:; "
            "font-src 'self'; "
            "base-uri 'none'"
        ),
        "X-Frame-Options": "DENY",
        "X-Content-Type-Options": "nosniff",
        "Referrer-Policy": "no-referrer",
    }


def _use_react_ui() -> bool:
    """True when the client-ID page should be served as the React shell.

    `CLIENT_ID_PROMPT_UI=html` is the rollback knob. In react mode a missing or
    half-built bundle degrades to the server-rendered template rather than
    serving a shell that can never hydrate.
    """
    if os.environ.get("CLIENT_ID_PROMPT_UI", "react").strip().lower() != "react":
        return False
    missing = [
        name for name in _AUTHORIZE_ASSETS
        if not (_STATIC_AUTHORIZE_DIR / name).is_file()
    ]
    if missing:
        logger.warning(
            "client_id_prompt_react_assets_missing",
            missing=",".join(sorted(missing)),
            asset_dir=str(_STATIC_AUTHORIZE_DIR),
        )
        return False
    return True


def _asset_version() -> int:
    """Cache-buster for the bundle URLs: authorize.js mtime, 0 if unavailable."""
    try:
        return int((_STATIC_AUTHORIZE_DIR / "authorize.js").stat().st_mtime)
    except OSError:
        return 0


def _page_data_json(error: str) -> str:
    """Serialise the shell's bootstrap data for the <script type="application/json"> block.

    `<` is escaped so no value can terminate the script element early
    (`</script>` breakout); `\\u003c` is still a plain `<` after JSON.parse.
    """
    payload = json.dumps({
        "error": error,
        "clientCenterUrl": _CLIENT_CENTER_URL,
        "docsUrl": _DOCS_URL,
    })
    return payload.replace("<", "\\u003c")


def _shell_security_headers() -> dict[str, str]:
    """Security headers for the React shell.

    Everything the page needs (bundle, stylesheet) is same-origin, so no
    inline-script nonce and no `'unsafe-inline'` are required. As on the
    server-rendered form, `form-action` is deliberately omitted: Chrome
    enforces it across the entire redirect chain, and the submit legitimately
    ends in a cross-origin redirect to the upstream IdP.
    """
    return {
        "Content-Security-Policy": (
            "default-src 'none'; "
            "script-src 'self'; "
            "style-src 'self'; "
            "img-src 'self' data:; "
            "font-src 'self'; "
            "base-uri 'none'"
        ),
        "X-Frame-Options": "DENY",
        "X-Content-Type-Options": "nosniff",
        "Referrer-Policy": "no-referrer",
        "Cache-Control": "no-store",
    }


def _render_authorize_shell(request: Any, error: str = "") -> str:
    """Render the minimal HTML shell that boots the React client-ID page.

    The <noscript> block is a fully functional plain-HTML fallback so the auth
    flow never hard-depends on JS (and keeps the smoke-test marker present).
    """
    version = _asset_version()
    noscript_error = (
        f'    <p role="alert">{html_mod.escape(error)}</p>\n' if error else ""
    )
    return (
        "<!doctype html>\n"
        '<html lang="en">\n'
        "<head>\n"
        '  <meta charset="utf-8" />\n'
        '  <meta name="viewport" content="width=device-width, initial-scale=1" />\n'
        "  <title>Connect to Aries MCP</title>\n"
        f'  <link rel="stylesheet" href="/authorize-assets/authorize.css?v={version}" />\n'
        "</head>\n"
        "<body>\n"
        '  <div id="root"></div>\n'
        '  <script type="application/json" id="page-data">'
        f'{_page_data_json(error)}</script>\n'
        f'  <script type="module" src="/authorize-assets/authorize.js?v={version}"></script>\n'
        "  <noscript>\n"
        "    <h1>Enter your Aries Client ID</h1>\n"
        f"{noscript_error}"
        '    <form method="GET" action="/authorize">\n'
        f"      {_hidden_inputs(request)}\n"
        '      <label for="_aries_cid_noscript">Client ID</label>\n'
        '      <input type="text" id="_aries_cid_noscript" name="_aries_cid" '
        'autocomplete="off" spellcheck="false" required />\n'
        "      <button type=\"submit\">Continue</button>\n"
        "    </form>\n"
        "  </noscript>\n"
        "</body>\n"
        "</html>\n"
    )


def _authorize_asset_response(filename: str) -> Response:
    """Serve one of the two whitelisted bundle files (no path traversal possible)."""
    media_type = _AUTHORIZE_ASSETS.get(filename)
    if media_type is None:
        return PlainTextResponse("Not Found", status_code=404)
    path = _STATIC_AUTHORIZE_DIR / filename
    if not path.is_file():
        logger.warning("authorize_asset_missing", filename=filename)
        return PlainTextResponse("Not Found", status_code=404)
    return FileResponse(
        path,
        media_type=media_type,
        headers={
            "Cache-Control": "public, max-age=3600",
            "X-Content-Type-Options": "nosniff",
        },
    )


def _client_id_form_response(
    request: Any, error: str = "", status_code: int = 200
) -> HTMLResponse:
    """Build the client-ID page response with explicit security headers."""
    if _use_react_ui():
        return HTMLResponse(
            content=_render_authorize_shell(request, error=error),
            status_code=status_code,
            headers=_shell_security_headers(),
        )
    script_nonce = secrets.token_urlsafe(16)
    page = _render_client_id_form(request, error=error, script_nonce=script_nonce)
    return HTMLResponse(
        content=page,
        status_code=status_code,
        headers=_form_security_headers(script_nonce),
    )


def _accept_pre_registered_client_ids() -> bool:
    from internal.config import get_config
    return get_config().oauth.accept_pre_registered_client_ids


def _uses_service_key() -> bool:
    from internal.config import get_config
    return get_config().oauth.uses_service_key


async def _check_client_id(client_id: str) -> str | None:
    """Why a Aries client_id can't complete a sign-in, or None if it can.

    Delegates to the running AriesOAuthProxy, which checks it against the
    same IdP token endpoint and callback URL as the real code exchange.
    """
    from internal.transport.mcp.server import get_mcp_server
    check = getattr(get_mcp_server().auth, "check_upstream_client_id", None)
    return await check(client_id) if check else None


async def _continue_with_client_id(
    request: Request,
    call_next: Any,
    mcp_client_id: str,
    aries_cid: str,
    shared_client_id: bool,
) -> Response:
    """Carry on with /authorize using aries_cid and remember it in this browser."""
    if shared_client_id:
        # A mapping stored under a shared client_id would be handed to the next
        # user of the same MCP client, so the id is used for this authorization
        # only. No redirect: it would drop the id.
        token = flow_aries_client_id.set(aries_cid)
        try:
            response = await call_next(request)
        finally:
            flow_aries_client_id.reset(token)
    else:
        # Awaited persist: the 302 below immediately triggers a follow-up
        # /authorize request that may land on a different pod, which must
        # find the mapping in MongoDB (its cache won't have it).
        await async_set_aries_client_id(mcp_client_id, aries_cid)
        clean_params = {
            k: v for k, v in request.query_params.items()
            if k != "_aries_cid"
        }
        response = RedirectResponse(
            url=f"/authorize?{urlencode(clean_params)}",
            status_code=302,
        )
    response.set_cookie(
        _REMEMBERED_CLIENT_ID_COOKIE,
        aries_cid,
        max_age=_REMEMBERED_CLIENT_ID_MAX_AGE_SECONDS,
        path="/authorize",
        secure=True,
        httponly=True,
        samesite="lax",
    )
    return response


class OAuthStorageErrorMiddleware(BaseHTTPMiddleware):
    """Catch key_value storage errors on OAuth endpoints and return 503.

    When MongoDB is unreachable, the key_value MongoDBStore raises
    StoreSetupError (first collection access) or StoreConnectionError
    (during operations).  Without this middleware these propagate as
    unhandled 500s.  This converts them to a structured 503 Service
    Unavailable with a Retry-After header.
    """

    async def dispatch(self, request: Request, call_next):
        try:
            return await call_next(request)
        except (StoreSetupError, StoreConnectionError) as exc:
            OAUTH_STORAGE_ERRORS_TOTAL.labels(
                error_type=type(exc).__name__,
            ).inc()
            logger.error(
                "OAuth storage unavailable",
                path=request.url.path,
                error_type=type(exc).__name__,
                error=str(exc),
            )
            return JSONResponse(
                status_code=503,
                content={
                    "error": "service_unavailable",
                    "error_description": (
                        "OAuth storage backend is temporarily unavailable. "
                        "Please retry later."
                    ),
                },
                headers={"Retry-After": "5"},
            )


class MCPMethodNotAllowedMiddleware(BaseHTTPMiddleware):
    """Return a JSON-RPC formatted 405 for the /mcp endpoint.

    Starlette/FastMCP's default 405 is a plain `{"detail": "Method Not Allowed"}`,
    which is unhelpful to JSON-RPC clients hitting /mcp with the wrong verb (e.g.
    GET instead of POST). This rewrites the body to the JSON-RPC envelope.
    """

    async def dispatch(self, request: Request, call_next: Any) -> Any:
        response = await call_next(request)

        if response.status_code != 405 or request.url.path.rstrip("/") != "/mcp":
            return response

        import json as _json

        body = _json.dumps({
            "jsonrpc": "2.0",
            "error": {"code": -32000, "message": "Method not allowed."},
            "id": None,
        }).encode()

        headers = dict(response.headers)
        headers["content-length"] = str(len(body))

        from starlette.responses import Response as StarletteResponse
        return StarletteResponse(
            content=body,
            status_code=405,
            headers=headers,
            media_type="application/json",
        )


class OAuthDiscoveryHintMiddleware(BaseHTTPMiddleware):
    """Enrich 401 responses with OAuth discovery hints for AI clients.

    When an unauthenticated request hits /mcp and gets a 401, the standard
    response only puts discovery info in the WWW-Authenticate header.  Most AI
    clients (Claude CLI, etc.) don't parse that header — they just see a 401 JSON
    body and stop.  This middleware intercepts those 401s and injects actionable
    discovery URLs and step-by-step instructions directly into the JSON body so
    the AI can follow the OAuth flow.
    """

    async def dispatch(self, request: Request, call_next: Any) -> Any:
        response = await call_next(request)

        if response.status_code != 401:
            return response

        from internal.config import get_config
        config = get_config()
        if not config.oauth.enabled:
            return response

        base_url = config.oauth.base_url or ""
        base_url = base_url.rstrip("/")

        body_chunks: list[bytes] = []
        async for chunk in response.body_iterator:
            body_chunks.append(chunk if isinstance(chunk, bytes) else chunk.encode())
        original_body = b"".join(body_chunks)

        try:
            import json as _json
            original = _json.loads(original_body)
        except Exception:
            original = {}

        discovery_body = {
            **original,
            "oauth_discovery": {
                "message": (
                    "This MCP server requires OAuth 2.1 authentication. "
                    "Follow the steps below to obtain a bearer token."
                ),
                "steps": [
                    {
                        "step": 1,
                        "action": "Discover protected resource metadata",
                        "method": "GET",
                        "url": f"{base_url}/.well-known/oauth-protected-resource",
                    },
                    {
                        "step": 2,
                        "action": "Discover OAuth authorization server endpoints",
                        "method": "GET",
                        "url": f"{base_url}/.well-known/oauth-authorization-server",
                    },
                    {
                        "step": 3,
                        "action": "Register a client via Dynamic Client Registration (DCR)",
                        "method": "POST",
                        "url": f"{base_url}/register",
                        "body": {
                            "redirect_uris": ["http://localhost/callback"],
                            "grant_types": ["authorization_code", "refresh_token"],
                            "token_endpoint_auth_method": "none",
                        },
                    },
                    {
                        "step": 4,
                        "action": "Open the authorization URL in a browser to authenticate",
                        "method": "GET (browser redirect)",
                        "url": f"{base_url}/authorize",
                        "params": "client_id=<from step 3>&redirect_uri=<from step 3>&response_type=code&code_challenge=<S256 PKCE>&code_challenge_method=S256",
                    },
                    {
                        "step": 5,
                        "action": "Exchange the authorization code for tokens",
                        "method": "POST",
                        "url": f"{base_url}/token",
                        "body": {
                            "grant_type": "authorization_code",
                            "code": "<from callback>",
                            "redirect_uri": "<same as step 4>",
                            "client_id": "<from step 3>",
                            "code_verifier": "<PKCE verifier>",
                        },
                    },
                    {
                        "step": 6,
                        "action": "Reconnect to /mcp with the bearer token",
                        "header": "Authorization: Bearer <access_token from step 5>",
                    },
                ],
            },
        }

        import json as _json
        enriched = _json.dumps(discovery_body).encode()

        headers = dict(response.headers)
        headers["content-length"] = str(len(enriched))

        from starlette.responses import Response as StarletteResponse
        return StarletteResponse(
            content=enriched,
            status_code=401,
            headers=headers,
            media_type="application/json",
        )


class ClientIDPromptMiddleware(BaseHTTPMiddleware):
    """Intercept GET /authorize to collect the user's real Aries client_id.

    Pre-registered mode only (OAUTH_ACCEPT_PRE_REGISTERED_CLIENT_IDS=true). In
    service-key mode the service signs every user in with its own client key, so
    there is no per-user client_id to collect and /authorize passes straight through.

    Aries does NOT support DCR. MCP clients either register a random UUID
    (DCR) or send a CIMD URL naming the client software (Claude.ai sends
    https://claude.ai/oauth/mcp-oauth-client-metadata); Aries knows neither.
    This middleware shows a branded HTML form to collect the real
    Aries-issued client_id.

    Logic on every GET /authorize:
      1. No client_id at all -> 400 (a form without it can never succeed)
      2. _aries_cid param present -> check it (format, then _check_client_id);
         on failure show the page with the reason, else continue with it
      3. Mapping already exists for a non-shared client_id -> pass through (no-op)
      4. client_id is a real (non-UUID) Aries id and pre-registered mode is
         on -> self-map and pass through (the proxy uses the raw id upstream;
         no reason to ask the user to re-type an id the URL already carries)
      5. The client_id remembered in this browser's cookie passes the same check
         -> continue with it, no page
      6. Otherwise (DCR UUID without mapping, or a shared client_id) -> show the
         client-ID page, with the reason if the remembered id failed

    Continuing with an id (_continue_with_client_id) stores the mapping (awaited)
    and 302s without _aries_cid. For a shared client_id (see
    _is_shared_client_id) nothing is stored: the request passes straight through
    with the id in flow_aries_client_id, so it applies to this authorization
    only. Either way the id is remembered in the browser cookie.

    It also serves the page's React bundle at GET /authorize-assets/{filename}
    (whitelisted filenames only), so the shell's same-origin CSP is satisfied
    without mounting a static app.
    """

    async def dispatch(self, request: Request, call_next: Any) -> Any:
        if request.method == "GET" and request.url.path.startswith(_AUTHORIZE_ASSETS_PREFIX):
            return _authorize_asset_response(
                request.url.path[len(_AUTHORIZE_ASSETS_PREFIX):]
            )

        if request.url.path != "/authorize" or request.method != "GET":
            return await call_next(request)

        if _uses_service_key():
            # The service signs users in with its own client key: there is no
            # per-user client_id to collect, so the client-ID page never applies.
            return await call_next(request)

        dcr_client_id = request.query_params.get("client_id", "").strip()
        aries_cid = request.query_params.get("_aries_cid", "").strip()

        if not dcr_client_id:
            logger.warning("client_id_prompt_missing_client_id")
            return HTMLResponse(
                content=create_error_html(
                    error_title="Missing client_id",
                    error_message=(
                        "The authorization request has no client_id parameter, so "
                        "authentication cannot proceed. Please restart the "
                        "connection from your MCP client."
                    ),
                ),
                status_code=400,
            )

        shared_client_id = _is_shared_client_id(dcr_client_id)

        if aries_cid:
            error = _validate_client_id(aries_cid) or await _check_client_id(
                aries_cid
            )
            if error:
                logger.info("client_id_form_shown", reason="invalid_submission")
                return _client_id_form_response(request, error=error, status_code=400)
            return await _continue_with_client_id(
                request, call_next, dcr_client_id, aries_cid, shared_client_id
            )

        if not shared_client_id and await async_get_aries_client_id(dcr_client_id):
            return await call_next(request)

        if (
            not _DCR_CLIENT_ID_PATTERN.match(dcr_client_id)
            and _validate_client_id(dcr_client_id) is None
            and _accept_pre_registered_client_ids()
        ):
            await async_set_aries_client_id(dcr_client_id, dcr_client_id)
            logger.info("client_id_selfmap_passthrough")
            return await call_next(request)

        error = ""
        if remembered := request.cookies.get(_REMEMBERED_CLIENT_ID_COOKIE, ""):
            error = _validate_client_id(remembered) or await _check_client_id(remembered)
            if not error:
                logger.info("client_id_form_skipped", reason="remembered_client_id")
                return await _continue_with_client_id(
                    request, call_next, dcr_client_id, remembered, shared_client_id
                )
            error = f"The client ID saved in this browser can't be used. {error}"

        logger.info(
            "client_id_form_shown",
            reason="remembered_client_id_rejected" if error
            else "shared_client_id" if shared_client_id
            else "dcr_client_id_without_mapping",
        )
        return _client_id_form_response(request, error=error)


# ---------------------------------------------------------------------------
# Middleware
# ---------------------------------------------------------------------------

def _attach_success_meta(
    result: Any,
    *,
    request_id: str,
    trace_id: str,
    tool_name: str,
    started_at: datetime,
    failed: bool,
) -> None:
    """Set the reserved ``_meta`` on a ToolResult from the call's provenance.

    Cache source/freshness and page-cap completeness are read from the
    per-call provenance collector; a call that recorded none gets no such keys.
    """
    if result is None or not hasattr(result, "meta"):
        return
    try:
        from internal.transport.mcp.tool_contract import build_success_meta

        prov = get_tool_provenance()
        result.meta = build_success_meta(
            request_id=request_id,
            trace_id=trace_id,
            tool_name=tool_name,
            started_at=started_at,
            ended_at=datetime.now(tz=timezone.utc),
            retry_count=0,
            final_status="failure" if failed else "success",
            source=prov.source if prov else None,
            as_of=prov.as_of if prov else None,
            cache_status=prov.cache_status if prov else None,
            fetched_at=prov.fetched_at if prov else None,
            completeness=prov.completeness if prov else None,
        )
    except Exception as meta_exc:
        logger.warning(f"Failed to attach _meta for tool={tool_name}: {meta_exc}")


class ToolCallTrackingMiddleware(Middleware):
    """Intercepts every tool call and writes an audit document to MongoDB."""

    async def on_call_tool(self, context: MiddlewareContext, call_next: Any) -> Any:
        # 1. Clear stale HTTP metadata and provenance from any previous request
        #    in this context, then open a fresh provenance collector for this call.
        clear_http_metadata()
        start_tool_provenance()

        # 2. Snapshot request identity before the tool runs.
        snapshot = await _snapshot_request_context(context)

        # Correlation ids are allocated at entry so the result _meta and the
        # tracking document share one request_id. trace_id follows the turn id
        # when the client sent one, so a turn's tool calls join up.
        request_id = str(uuid.uuid4())
        trace_id = snapshot.turn_id or str(uuid.uuid4())
        corr_token = set_correlation_ids(request_id, trace_id)

        started_at = datetime.now(tz=timezone.utc)
        result = None
        failed = False
        error_code = ""
        failure_stage = ""
        failure_reason = ""
        is_retryable = False

        try:
            result = await call_next(context)

            # Detect application-level failures (tools return error dicts on failure)
            if isinstance(result, dict) and "error" in result:
                failed = True
                error_code = str(result.get("error", ""))
                failure_reason = str(result.get("message", ""))
                failure_stage = "tool_execution"
                is_retryable = False
            elif (
                result is not None
                and isinstance(getattr(result, "structured_content", None), dict)
                and "error" in result.structured_content
            ):
                failed = True
                error_code = str(result.structured_content.get("error", ""))
                failure_reason = str(result.structured_content.get("message", ""))
                failure_stage = "tool_execution"
                is_retryable = False

            # Attach the reserved _meta via the native ToolResult.meta channel
            # (maps to MCP `_meta`); the business payload is left untouched.
            _attach_success_meta(
                result,
                request_id=request_id,
                trace_id=trace_id,
                tool_name=context.message.name,
                started_at=started_at,
                failed=failed or bool(error_code),
            )
            return result

        except Exception as exc:
            failed = True
            error_code = type(exc).__name__
            failure_reason = str(exc)
            failure_stage = "tool_exception"
            is_retryable = False
            raise

        finally:
            ended_at = datetime.now(tz=timezone.utc)
            reset_correlation_ids(corr_token)
            clear_tool_provenance()

            # Pull HTTP metadata written by api_request() during the tool call.
            http_meta = get_http_metadata()

            # If the HTTP layer also recorded an error, prefer its error details
            # (e.g. timeout / network error) when the tool itself didn't set them.
            if http_meta and not error_code:
                error_code = http_meta.error_code
                failure_reason = http_meta.failure_reason
                is_retryable = http_meta.is_retryable
                if error_code:
                    failed = True
                    failure_stage = "upstream_http"

            # Prometheus metrics (in-memory, zero latency)
            _duration_s = (ended_at - started_at).total_seconds()
            _status_label = "failure" if failed else "pass"
            TOOL_CALL_DURATION.labels(tool_name=context.message.name, status=_status_label).observe(_duration_s)
            TOOL_CALLS_TOTAL.labels(tool_name=context.message.name, status=_status_label, failure_stage=failure_stage).inc()

            task = asyncio.create_task(
                _track_in_background(
                    snapshot=snapshot,
                    request_id=request_id,
                    trace_id=trace_id,
                    tool_name=context.message.name,
                    tool_arguments=dict(context.message.arguments or {}),
                    started_at=started_at,
                    ended_at=ended_at,
                    failed=failed,
                    error_code=error_code,
                    failure_stage=failure_stage,
                    failure_reason=failure_reason,
                    is_retryable=is_retryable,
                    http_meta=http_meta,
                )
            )
            _background_tasks.add(task)
            task.add_done_callback(_background_tasks.discard)


# ---------------------------------------------------------------------------
# Background tracker
# ---------------------------------------------------------------------------

async def _track_in_background(
    *,
    snapshot: "_RequestSnapshot",
    request_id: str,
    trace_id: str,
    tool_name: str,
    tool_arguments: Dict[str, Any],
    started_at: datetime,
    ended_at: datetime,
    failed: bool,
    error_code: str,
    failure_stage: str,
    failure_reason: str,
    is_retryable: bool,
    http_meta: Any,
) -> None:
    """Run off the response path: build the tracking doc and hand off to tracker."""
    try:
        status = "failure" if failed else "pass"

        method = ""
        host = ""
        url_path = ""
        http_status: Optional[int] = None
        upstream_request_id = ""

        if http_meta is not None:
            method = http_meta.method
            host = http_meta.host
            url_path = http_meta.url_path
            http_status = http_meta.http_status
            upstream_request_id = http_meta.upstream_request_id
            if not error_code:
                error_code = http_meta.error_code
                failure_reason = http_meta.failure_reason
                is_retryable = http_meta.is_retryable

        # Reuse the call's correlation ids; compute one fingerprint for both sinks.
        fingerprint = hashlib.sha256(
            f"{tool_name}:{method.upper()}:{url_path}".encode()
        ).hexdigest()
        tool_arguments_redacted = _redact_arguments(tool_arguments)
        environment = os.environ.get("ENVIRONMENT", "production")
        service_version = os.environ.get("SERVICE_VERSION", "unknown")

        tracker.track_tool_call(
            request_id=request_id,
            trace_id=trace_id,
            backend_id=snapshot.backend_id,
            chat_id=snapshot.chat_id,
            conversation_id=snapshot.conversation_id,
            user_session_id=snapshot.user_session_id,
            turn_id=snapshot.turn_id,
            tool_name=tool_name,
            tool_arguments_redacted=tool_arguments_redacted,
            started_at=started_at,
            ended_at=ended_at,
            method=method,
            host=host,
            url_path=url_path,
            http_status=http_status,
            upstream_request_id=upstream_request_id,
            status=status,
            error_code=error_code,
            failure_stage=failure_stage,
            failure_reason=failure_reason,
            is_retryable=is_retryable,
            auth_header_present=snapshot.auth_header_present,
            granted_scopes=snapshot.granted_scopes,
            required_scopes="",
            environment=environment,
            service_version=service_version,
            retry_attempt=0,
            fingerprint=fingerprint,
        )

        # S3 WORM archival -- independent fire-and-forget task (Option A: no shared state
        # with MongoDB task; only pre-computed request_id and fingerprint are shared).
        worm_account_id = str(tool_arguments.get("account_id") or "") or snapshot.account_id
        archive_tool_call(ToolCallRecord(
            request_id=request_id,
            backend_id=snapshot.backend_id,
            account_id=worm_account_id,
            mcp_session_id=snapshot.mcp_session_id,
            client_id=snapshot.client_id,
            tool_name=tool_name,
            tool_arguments_redacted=tool_arguments_redacted,
            started_at=started_at,
            ended_at=ended_at,
            method=method,
            host=host,
            url_path=url_path,
            http_status=http_status,
            upstream_request_id=upstream_request_id,
            status=status,
            error_code=error_code,
            failure_stage=failure_stage,
            failure_reason=failure_reason,
            is_retryable=is_retryable,
            auth_header_present=snapshot.auth_header_present,
            granted_scopes=snapshot.granted_scopes,
            required_scopes="",
            environment=environment,
            service_version=service_version,
            retry_attempt=0,
            fingerprint=fingerprint,
        ))
    except Exception as exc:
        logger.warning(
            "ToolCallTrackingMiddleware: background tracking failed",
            error=str(exc),
            tool_name=tool_name,
        )


# ---------------------------------------------------------------------------
# Request context snapshot
# ---------------------------------------------------------------------------

class _RequestSnapshot:
    """Immutable snapshot of per-request identity captured before the tool runs."""

    __slots__ = (
        "trace_id",
        "backend_id",
        "account_id",
        "chat_id",
        "conversation_id",
        "user_session_id",
        "turn_id",
        "auth_header_present",
        "granted_scopes",
        "mcp_session_id",
        "client_id",
    )

    def __init__(
        self,
        trace_id: str = "",
        backend_id: str = "",
        account_id: str = "",
        chat_id: str = "",
        conversation_id: str = "",
        user_session_id: str = "",
        turn_id: str = "",
        auth_header_present: bool = False,
        granted_scopes: str = "",
        mcp_session_id: str = "",
        client_id: str = "",
    ) -> None:
        self.trace_id = trace_id
        self.backend_id = backend_id
        self.account_id = account_id
        self.chat_id = chat_id
        self.conversation_id = conversation_id
        self.user_session_id = user_session_id
        self.turn_id = turn_id
        self.auth_header_present = auth_header_present
        self.granted_scopes = granted_scopes
        self.mcp_session_id = mcp_session_id
        self.client_id = client_id


async def _snapshot_request_context(context: MiddlewareContext) -> "_RequestSnapshot":
    """Extract identity fields from the FastMCP context and HTTP headers."""
    trace_id = ""
    backend_id = ""
    account_id = ""
    chat_id = ""
    conversation_id = ""
    user_session_id = ""
    turn_id = ""
    auth_header_present = False
    granted_scopes = ""
    mcp_session_id = ""
    client_id = ""
    access_token = None

    try:
        from fastmcp.server.dependencies import get_access_token, get_http_headers

        # --- Auth context ---
        try:
            access_token = get_access_token()
            if access_token and access_token.token:
                auth_header_present = True
                claims = getattr(access_token, "claims", None) or {}
                account_id = str(
                    claims.get("account_id")
                    or claims.get("accountId")
                    or claims.get("acct")
                    or ""
                )
                scopes = getattr(access_token, "scopes", None)
                if scopes:
                    granted_scopes = " ".join(scopes) if isinstance(scopes, (list, tuple)) else str(scopes)
                client_id = getattr(access_token, "client_id", "") or ""
        except Exception:
            pass

        # --- HTTP headers ---
        try:
            headers = get_http_headers() or {}
            # Resolve backend_id from the Aries token's own backend_id claim first. With a
            # service key every user's token carries the same client_id, so a lookup keyed
            # by client_id would name whoever signed in last; it is used only outside that
            # mode. The mapping lookup is async so MongoDB is checked on cold-start misses.
            token_claims = (getattr(access_token, "claims", None) or {}) if access_token else {}
            token_client_id = getattr(access_token, "client_id", "") if access_token else ""
            if token_claims.get("backend_id"):
                backend_id = str(token_claims["backend_id"])
            elif _uses_service_key():
                logger.info("backend_id_claim_missing_service_key")
            elif token_client_id:
                backend_id = await async_get_backend_id(token_client_id) or ""
                if backend_id:
                    logger.info(
                        "backend_id_resolved_from_mapping",
                        client_id=token_client_id,
                    )
                else:
                    logger.info(
                        "backend_id_not_found_in_mapping",
                        client_id=token_client_id,
                    )
            else:
                logger.info("backend_id_mapping_skipped_no_client_id")
            if not account_id:
                account_id = headers.get("x-account-id") or headers.get("X-Account-ID") or ""
            chat_id = headers.get("x-chat-id") or headers.get("X-Chat-ID") or ""
            conversation_id = (
                headers.get("x-conversation-id") or headers.get("X-Conversation-ID") or ""
            )
            user_session_id = (
                headers.get("x-user-session-id") or headers.get("X-User-Session-ID") or ""
            )
            turn_id = headers.get("x-turn-id") or headers.get("X-Turn-ID") or ""
            trace_id = (
                headers.get("x-trace-id")
                or headers.get("X-Trace-ID")
                or headers.get("x-request-id")
                or headers.get("X-Request-ID")
                or ""
            )
            if not auth_header_present:
                auth_val = headers.get("authorization") or headers.get("Authorization") or ""
                auth_header_present = bool(auth_val)
        except Exception:
            pass

        # --- MCP session ID ---
        try:
            fctx = context.fastmcp_context
            if fctx is not None and hasattr(fctx, "session_id"):
                mcp_session_id = fctx.session_id or ""
                if not conversation_id:
                    conversation_id = mcp_session_id
        except Exception:
            pass

    except Exception as exc:
        logger.debug("ToolCallTrackingMiddleware: context snapshot failed", error=str(exc))

    logger.info(
        "request_context_resolved",
        backend_id=bool(backend_id),
        account_id=bool(account_id),
        client_id=bool(client_id),
        auth_header_present=auth_header_present,
    )

    return _RequestSnapshot(
        trace_id=trace_id,
        backend_id=backend_id,
        account_id=account_id,
        chat_id=chat_id,
        conversation_id=conversation_id,
        user_session_id=user_session_id,
        turn_id=turn_id,
        auth_header_present=auth_header_present,
        granted_scopes=granted_scopes,
        mcp_session_id=mcp_session_id,
        client_id=client_id,
    )


# ---------------------------------------------------------------------------
# Argument redaction
# ---------------------------------------------------------------------------

_SENSITIVE_KEYS = frozenset({
    "password", "token", "secret", "api_key", "apikey", "authorization",
    "bearer", "credential", "private_key", "access_token", "refresh_token",
})


def _redact_arguments(arguments: Dict[str, Any]) -> Dict[str, Any]:
    """Return a shallow copy of arguments with sensitive values replaced."""
    redacted: Dict[str, Any] = {}
    for key, value in arguments.items():
        if key.lower() in _SENSITIVE_KEYS:
            redacted[key] = "[REDACTED]"
        else:
            redacted[key] = value
    return redacted
