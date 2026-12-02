"""Aries OAuth Proxy - supports pre-registered client IDs from aries.com.

When OAUTH_ACCEPT_PRE_REGISTERED_CLIENT_IDS is enabled, unknown client_ids are
auto-registered and passed through to Aries as the upstream client (PKCE-only).
Aries validates client_id at auth time; PKCE protects the code exchange.
"""

from __future__ import annotations

import hashlib
import secrets
import time
from base64 import urlsafe_b64encode
from typing import Any
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx
from authlib.integrations.httpx_client import AsyncOAuth2Client
from key_value.aio.adapters.pydantic import PydanticAdapter
from mcp.server.auth.provider import (
    AuthorizationCode,
    AuthorizationParams,
    RefreshToken,
    TokenError,
)
from mcp.shared.auth import OAuthClientInformationFull, OAuthToken
from pydantic import AnyUrl, BaseModel
from starlette.requests import Request
from starlette.responses import HTMLResponse, RedirectResponse
from typing_extensions import override

from fastmcp.server.auth.oauth_proxy import OAuthProxy
from fastmcp.server.auth.oauth_proxy.models import (
    ClientCode,
    JTIMapping,
    ProxyDCRClient,
    RefreshTokenMetadata,
    _hash_token,
)
from fastmcp.server.auth.oauth_proxy.ui import create_error_html
from internal.config import get_config
from internal.infra.observability.logger import get_logger
from internal.transport.mcp.auth.backend_id_mapping import set_backend_id
from internal.transport.mcp.auth.backend_id_resolver import resolve_user_profile
from internal.transport.mcp.auth.client_mapping import (
    async_get_aries_client_id,
    flow_aries_client_id,
    get_aries_client_id,
)

logger = get_logger(__name__)

# check_upstream_client_id runs while the user waits for the redirect to the IdP,
# and an inconclusive check lets the sign-in go ahead anyway, so keep it short.
_CLIENT_ID_CHECK_TIMEOUT_SECONDS = 5


class UpstreamClientBinding(BaseModel):
    """The Aries client_id one transaction's upstream authorize URL carried."""

    upstream_client_id: str


def _http_timeout_seconds() -> int:
    return get_config().oauth.http_timeout_seconds


def _auth_code_expiry_seconds() -> int:
    return get_config().oauth.auth_code_expiry_seconds


def _transaction_lifetime_seconds() -> int:
    """Lifetime the parent OAuthProxy gives a stored transaction (proxy.py: ttl=15*60).

    Used to re-store a claimed transaction with its remaining lifetime when an IdP
    exchange fails. See OAuthConfig.transaction_lifetime_seconds — the configured
    value must match the library's hardcoded TTL.
    """
    return get_config().oauth.transaction_lifetime_seconds


def _upstream_access_token_seconds() -> int:
    """Cognito access token TTL fallback when upstream omits expires_in."""
    return get_config().oauth.upstream_access_token_seconds


def _placeholder_redirect_uri() -> str:
    """Stand-in redirect_uri for synthesized (non-DCR) clients."""
    return get_config().oauth.placeholder_redirect_uri


def _mcp_access_lifetime_seconds() -> int:
    return get_config().oauth.mcp_access_token_lifetime_seconds


def _mcp_refresh_lifetime_seconds() -> int:
    return get_config().oauth.mcp_refresh_token_lifetime_seconds


def _upstream_state_ttl_seconds() -> int:
    """Storage TTL for the upstream token set (and its JTI mappings).

    ``load_access_token`` must find the upstream token set on *every* request for
    the entire lifetime of the MCP access/refresh tokens that reference it. It must
    therefore outlive the longest-lived such token; otherwise MongoDB's TTL index
    reaps it while a still-valid MCP token points at it, and every subsequent
    request fails the token swap (401 -> forced re-auth / connector disconnect).
    Always ``max`` of both lifetimes so a future divergence between them can't
    reintroduce the shrink-to-refresh-lifetime bug.
    """
    return max(_mcp_access_lifetime_seconds(), _mcp_refresh_lifetime_seconds())


class AriesOAuthProxy(OAuthProxy):
    """OAuth Proxy that signs users in to Aries as one of two upstream clients.

    Service-key mode (OAUTH_UPSTREAM_CLIENT_ID set, pre-registration off): every
    MCP client, whether it registered by DCR or CIMD, is signed in with the one
    service client_id, as a public client with PKCE and no secret. No client-ID page
    is shown and the sign-in is not tied to a per-user client.

    Pre-registered mode (accept_pre_registered_client_ids=True): each user's own
    Aries client_id is the upstream client, PKCE-only with no secret. Unknown
    client_ids are passed through to Aries, which validates them at auth time.

    In both modes sign-in resolves the user's Aries profile after the code exchange.
    Refresh uses the client a token was issued to: the service key for tokens issued
    in service-key mode, or the user's own client for tokens issued before the switch.
    """

    def __init__(
        self,
        *,
        accept_pre_registered_client_ids: bool = False,
        **kwargs: Any,
    ) -> None:
        super().__init__(**kwargs)
        self._accept_pre_registered = accept_pre_registered_client_ids
        # txn_id -> the client_id the IdP issues that transaction's code for. See
        # authorize(); same shared storage (and so every pod) as the transactions.
        self._upstream_client_binding_store: PydanticAdapter[UpstreamClientBinding] = (
            PydanticAdapter[UpstreamClientBinding](
                key_value=self._client_storage,
                pydantic_model=UpstreamClientBinding,
                default_collection="aries-upstream-client-bindings",
                raise_on_validation_error=True,
            )
        )

    @property
    def _uses_service_key(self) -> bool:
        """One confidential upstream client (the service key) signs every user in."""
        return bool(self._upstream_client_id) and not self._accept_pre_registered

    def _is_pre_registered_client(self, client_id: str | None) -> bool:
        """Check if client_id should be treated as pre-registered.
        
        When accept_pre_registered_client_ids is enabled, all unknown client_ids
        are passed through to Aries for validation.
        """
        if not client_id or not self._accept_pre_registered:
            return False
        return True

    @override
    async def get_client(self, client_id: str) -> OAuthClientInformationFull | None:
        """Get client - synthesize a client for Aries pre-registered client_ids."""
        client = await super().get_client(client_id)
        if client is not None:
            return client

        if not self._is_pre_registered_client(client_id):
            return None

        # Synthesize a client for a client_id that never went through DCR (or whose
        # DCR record is gone from the store) — e.g. claude.ai, which sends a
        # pre-registered Aries client_id straight to /authorize. Without this the
        # SDK rejects the request outright.
        #
        # The client's redirect_uri is validated against allowed_redirect_uri_patterns,
        # NOT against redirect_uris: a client that skipped DCR never told us its real
        # callback, so the placeholder below is not a meaningful comparison target.
        # Those patterns must therefore be non-empty — see
        # OAuthConfig.allowed_client_redirect_uris for what an unset allowlist allows.
        #
        # Deliberately not written to _client_store: a persisted copy would pin this
        # client_id to the placeholder redirect_uri, and if the allowlist is ever
        # cleared it would start rejecting the client's real callback with
        # "Redirect URI '...' not registered for client".
        return ProxyDCRClient(
            client_id=client_id,
            client_secret=None,
            redirect_uris=[AnyUrl(_placeholder_redirect_uri())],
            grant_types=["authorization_code", "refresh_token"],
            scope=self._default_scope_str,
            token_endpoint_auth_method="none",
            allowed_redirect_uri_patterns=self._allowed_client_redirect_uris,
            client_name=None,
        )

    def _idp_callback_url(self) -> str:
        """This server's IdP callback: the redirect_uri of every upstream request."""
        return f"{str(self.base_url).rstrip('/')}{self._redirect_path}"

    async def check_upstream_client_id(self, client_id: str) -> str | None:
        """Why client_id can't complete a sign-in here, or None if it can (or if unsure).

        POSTs a dummy authorization code to the IdP token endpoint. The IdP checks
        the client, then its redirect URIs, and only then the code, so "invalid
        code" means the client exists and has this server's callback registered.
        Any other outcome returns None and the sign-in goes ahead as before.
        """
        try:
            async with httpx.AsyncClient(
                timeout=_CLIENT_ID_CHECK_TIMEOUT_SECONDS,
                headers=get_config().http_default_headers.to_dict(),
            ) as http:
                response = await http.post(
                    self._upstream_token_endpoint,
                    data={
                        "grant_type": "authorization_code",
                        "client_id": client_id,
                        "code": "client-id-check",
                        "code_verifier": "client-id-check",
                        "redirect_uri": self._idp_callback_url(),
                    },
                )
            code = (response.json().get("codes") or [{}])[0].get("code")
        except Exception as exc:
            logger.warning("client_id_check_inconclusive", error=str(exc))
            return None

        if code == "CLIENT_NOT_FOUND":
            logger.info("client_id_check_failed", code=code)
            return (
                "This client ID doesn't exist or is inactive. "
                "Check it in the Client Center."
            )
        if code == "INVALID_REDIRECT_URI":
            logger.info("client_id_check_failed", code=code)
            return (
                f"This client ID isn't set up for MCP: its redirect URIs must include "
                f"{self._idp_callback_url()}. Add it in the Client Center, or create "
                f"a key with Generate MCP Key. Changes can take up to 5 minutes."
            )
        if code != "INVALID_CODE":
            logger.warning(
                "client_id_check_inconclusive", status=response.status_code, code=code
            )
        return None

    def _get_upstream_client_id(self, transaction: dict[str, Any]) -> str:
        """Return the client_id used when MCP redirects to Aries for authorization.
        Use this same client_id for token exchange - the code was issued for it.

        Checks the middleware-collected mapping first (DCR UUID -> real Aries
        client_id) because Aries does not support DCR.
        """
        if self._uses_service_key:
            # Service key: every user signs in with the one client this service holds.
            # Checked before the mappings: a per-user mapping left from pre-registered
            # mode (in MongoDB, or warmed into this pod's cache by a callback) must not
            # route a new sign-in around the key. Sign-ins already in flight are
            # unaffected; their callback uses the recorded upstream client binding.
            return self._upstream_client_id
        client_id = transaction.get("client_id")
        mapped = get_aries_client_id(client_id) if client_id else None
        if mapped:
            return mapped
        if self._is_pre_registered_client(client_id):
            return client_id
        raise ValueError(
            f"Cannot resolve upstream client_id for transaction "
            f"(client_id={client_id!r}). All clients must be pre-registered "
            f"when using AriesOAuthProxy."
        )

    @override
    def _build_upstream_authorize_url(
        self, txn_id: str, transaction: dict[str, Any]
    ) -> str:
        """Use the client_id MCP sends to Aries when redirecting for authorization.

        A shared client_id has no mapping: its Aries client_id is the one
        entered on the form for this request (see ClientIDPromptMiddleware).
        """
        upstream_client_id = (
            flow_aries_client_id.get() or self._get_upstream_client_id(transaction)
        )

        query_params: dict[str, Any] = {
            "response_type": "code",
            "client_id": upstream_client_id,
            "redirect_uri": self._idp_callback_url(),
            "state": txn_id,
        }

        scopes_to_use = transaction.get("scopes") or self.required_scopes or []
        if scopes_to_use:
            query_params["scope"] = " ".join(scopes_to_use)

        proxy_code_verifier = transaction.get("proxy_code_verifier")
        if proxy_code_verifier:
            challenge_bytes = hashlib.sha256(proxy_code_verifier.encode()).digest()
            proxy_code_challenge = (
                urlsafe_b64encode(challenge_bytes).decode().rstrip("=")
            )
            query_params["code_challenge"] = proxy_code_challenge
            query_params["code_challenge_method"] = "S256"

        if resource := transaction.get("resource"):
            query_params["resource"] = resource

        if self._extra_authorize_params:
            query_params.update(self._extra_authorize_params)

        separator = "&" if "?" in self._upstream_authorization_endpoint else "?"
        return f"{self._upstream_authorization_endpoint}{separator}{urlencode(query_params)}"

    @override
    async def authorize(
        self, client: OAuthClientInformationFull, params: AuthorizationParams
    ) -> str:
        """Record the client_id this transaction's upstream authorize URL carries.

        The IdP issues the code for that client_id and the callback must exchange it
        with the same one. For a shared client_id that value exists only in this
        request, and a stored mapping can change before the callback arrives.
        """
        url = await super().authorize(client, params)
        query = parse_qs(urlsplit(url).query)
        if txn_id := query.get("txn_id", [""])[0]:
            # Consent on: the parent returned /consent?txn_id=..., and
            # _submit_consent builds the upstream URL in a later request. Resolve
            # the client_id now, while this request still carries it.
            upstream_client_id = flow_aries_client_id.get() or (
                self._get_upstream_client_id({"client_id": client.client_id})
            )
        else:
            # Consent off (the default): the parent returned the URL built by
            # _build_upstream_authorize_url.
            txn_id = query.get("state", [""])[0]
            upstream_client_id = query.get("client_id", [""])[0]
        if txn_id and upstream_client_id:
            await self._upstream_client_binding_store.put(
                key=txn_id,
                value=UpstreamClientBinding(upstream_client_id=upstream_client_id),
                ttl=_transaction_lifetime_seconds(),
            )
        return url

    @override
    async def _submit_consent(
        self, request: Request
    ) -> RedirectResponse | HTMLResponse:
        """Build the upstream authorize URL with the client_id authorize() recorded.

        With consent on, the parent builds that URL here, in a later request than
        /authorize, where flow_aries_client_id no longer holds a shared
        client_id's Aries client_id.
        """
        txn_id = str((await request.form()).get("txn_id", ""))
        binding = (
            await self._upstream_client_binding_store.get(key=txn_id) if txn_id else None
        )
        token = flow_aries_client_id.set(
            binding.upstream_client_id if binding else None
        )
        try:
            return await super()._submit_consent(request)
        finally:
            flow_aries_client_id.reset(token)

    @override
    async def exchange_authorization_code(
        self,
        client: OAuthClientInformationFull,
        authorization_code: AuthorizationCode,
    ) -> OAuthToken:
        """Two corrections to parent's behavior on initial token issuance:

        1. Restore upstream_token_set.expires_at to the REAL Cognito access
           token expiry (~55 min) instead of the long MCP lifetime parent
           stored. FastMCP's load_access_token uses expires_at to decide
           whether to transparently refresh upstream.
        2. Re-stamp the refresh-JTI mapping TTL from parent's hardcoded 30
           days to the configured MCP refresh lifetime (1 week), so MongoDB
           TTL index does not delete the mapping before the JWT exp.
        """
        result = await super().exchange_authorization_code(client, authorization_code)

        try:
            access_payload = self.jwt_issuer.verify_token(result.access_token)
            access_jti = access_payload.get("jti")
            if access_jti:
                jti_mapping = await self._jti_mapping_store.get(key=access_jti)
                if jti_mapping:
                    upstream_id = jti_mapping.upstream_token_id
                    ts = await self._upstream_token_store.get(key=upstream_id)
                    if ts:
                        real_upstream_expires_in = (
                            (ts.raw_token_data or {}).get("_real_upstream_expires_in")
                            or _upstream_access_token_seconds()
                        )
                        ts.expires_at = time.time() + int(real_upstream_expires_in)
                        # TTL must cover the access-token lifetime, not just the
                        # refresh lifetime: this record backs the long-lived MCP
                        # access JWT on every request. See _upstream_state_ttl_seconds.
                        await self._upstream_token_store.put(
                            key=upstream_id,
                            value=ts,
                            ttl=_upstream_state_ttl_seconds(),
                        )
                        logger.debug(
                            "oauth_initial_issuance_upstream_expires_at_corrected",
                            upstream_token_id_prefix=upstream_id[:8],
                            upstream_access_seconds=int(real_upstream_expires_in),
                        )
        except Exception as exc:
            logger.warning(
                "oauth_initial_issuance_upstream_correction_failed",
                error=str(exc),
            )

        if result.refresh_token:
            try:
                payload = self.jwt_issuer.verify_token(
                    result.refresh_token, expected_token_use="refresh"
                )
                refresh_jti = payload.get("jti")
                if refresh_jti:
                    existing = await self._jti_mapping_store.get(key=refresh_jti)
                    if existing:
                        long_ttl = _mcp_refresh_lifetime_seconds()
                        await self._jti_mapping_store.put(
                            key=refresh_jti,
                            value=existing,
                            ttl=long_ttl,
                        )
                        logger.debug(
                            "oauth_initial_issuance_jti_mapping_ttl_extended",
                            refresh_jti_prefix=refresh_jti[:8],
                            ttl_seconds=long_ttl,
                        )
            except Exception as exc:
                logger.warning(
                    "oauth_initial_issuance_jti_mapping_extension_failed",
                    error=str(exc),
                )

        return result

    async def _restore_claimed_transaction(
        self, txn_id: str, transaction_model: Any
    ) -> None:
        """Re-store a transaction that was claimed (deleted) up front when the IdP
        code exchange then fails.

        The claim exists to stop concurrent duplicate callbacks from redeeming the
        same single-use code twice. But when the exchange itself fails, the code
        was NOT redeemed, so keeping the transaction deleted would permanently
        lock out a legitimate retry (e.g. the user refreshing the error page after
        a transient IdP blip) with a spurious "invalid transaction" error. Putting
        it back — with its remaining lifetime, not a fresh one — restores the
        pre-fix behavior for the failure case while keeping the concurrency guard.
        """
        remaining = int(
            _transaction_lifetime_seconds()
            - (time.time() - transaction_model.created_at)
        )
        if remaining <= 0:
            return
        try:
            await self._transaction_store.put(
                key=txn_id, value=transaction_model, ttl=remaining
            )
        except Exception as exc:
            logger.warning(
                "Failed to restore claimed transaction after exchange failure",
                txn_id=txn_id,
                error=str(exc),
            )

    @override
    async def _handle_idp_callback(
        self, request: Request
    ) -> HTMLResponse | RedirectResponse:
        """Handle IdP callback - use pre-registered client_id for token exchange when applicable."""
        idp_code = request.query_params.get("code")
        txn_id = request.query_params.get("state")
        error = request.query_params.get("error")

        if error:
            error_description = request.query_params.get("error_description")
            logger.error("IdP callback error", error=error, error_description=error_description)
            # Forward the error to the MCP client (RFC 6749 4.1.2.1), as the parent's
            # callback does, so a cancelled sign-in ends the client's flow instead of
            # leaving it waiting. The transaction is deleted: nothing can complete it now.
            transaction_model = (
                await self._transaction_store.get(key=txn_id) if txn_id else None
            )
            if transaction_model and self._validate_client_redirect_uri(
                transaction_model.client_redirect_uri
            ):
                await self._transaction_store.delete(key=txn_id)
                error_params = {"error": error, "state": transaction_model.client_state}
                if error_description:
                    error_params["error_description"] = error_description
                client_redirect_uri = transaction_model.client_redirect_uri
                separator = "&" if "?" in client_redirect_uri else "?"
                return RedirectResponse(
                    url=f"{client_redirect_uri}{separator}{urlencode(error_params)}",
                    status_code=302,
                )
            return HTMLResponse(
                content=create_error_html(
                    error_title="OAuth Error",
                    error_message=f"Authentication failed: {error_description or 'Unknown error'}",
                    error_details={"Error Code": error} if error else None,
                ),
                status_code=400,
            )

        if not idp_code or not txn_id:
            logger.error("IdP callback missing code or transaction ID")
            return HTMLResponse(
                content=create_error_html(
                    error_title="OAuth Error",
                    error_message="Missing authorization code or transaction ID from the identity provider.",
                ),
                status_code=400,
            )

        transaction_model = await self._transaction_store.get(key=txn_id)
        if not transaction_model:
            logger.error("IdP callback with invalid transaction ID")
            return HTMLResponse(
                content=create_error_html(
                    error_title="OAuth Error",
                    error_message="Invalid or expired authorization transaction. Please try authenticating again.",
                ),
                status_code=400,
            )

        # Consent on: /consent gave the approving browser a signed cookie binding it
        # to this transaction, so a different browser (someone lured to the IdP URL
        # of a sign-in they did not start) must not complete it. The parent's
        # callback runs this confused-deputy check; this override replaces that
        # callback. Checked before the claim, so a rejected callback leaves the
        # transaction to the browser that approved it.
        consent_required = self._require_authorization_consent in (True, "remember")
        if consent_required:
            consent_token = transaction_model.consent_token
            if not consent_token:
                logger.error("Transaction missing consent_token", txn_id=txn_id)
                return HTMLResponse(
                    content=create_error_html(
                        error_title="Authorization Error",
                        error_message=(
                            "Invalid authorization flow. Please try authenticating again."
                        ),
                    ),
                    status_code=403,
                )
            if not self._verify_consent_binding_cookie(request, txn_id, consent_token):
                logger.warning(
                    "Consent binding cookie missing or invalid "
                    "(possible confused deputy attack)",
                    txn_id=txn_id,
                )
                return HTMLResponse(
                    content=create_error_html(
                        error_title="Authorization Error",
                        error_message=(
                            "Authorization session mismatch. This can happen if you "
                            "followed a link from another person or your session "
                            "expired. Please try authenticating again."
                        ),
                    ),
                    status_code=403,
                )

        # The client_id the IdP issued this code for (see authorize()). Read before
        # the claim below, so a storage error here leaves the transaction retryable.
        binding = await self._upstream_client_binding_store.get(key=txn_id)

        # Atomically claim this transaction BEFORE redeeming the single-use IdP
        # authorization code. Browsers, security proxies, and link scanners
        # routinely fire the callback URL more than once (prefetch / safe-browsing
        # scan / retry). Without a claim, concurrent callbacks both pass the
        # transaction check above and both POST the same code to the IdP; one
        # wins, the other gets "invalid or expired authorization code" (the IdP
        # correctly rejecting a reused code) and clobbers the winner's redirect
        # with an OAuth error page.
        #
        # store.delete() maps to MongoDB delete_one() -> bool(deleted_count), so
        # exactly one concurrent caller gets True across all pods. The loser
        # returns without touching the IdP. This also replaces the previous
        # end-of-flow delete (the code is claimed once, here). If the exchange
        # later fails (code not redeemed), the claim is released via
        # _restore_claimed_transaction so legitimate retries still work.
        claimed = await self._transaction_store.delete(key=txn_id)
        if not claimed:
            logger.info(
                "Duplicate IdP callback ignored; transaction already claimed",
                txn_id=txn_id,
            )
            return HTMLResponse(
                content=create_error_html(
                    error_title="Authentication in progress",
                    error_message=(
                        "This sign-in is already being completed in another tab or "
                        "request. You can safely close this window and return to your "
                        "application."
                    ),
                ),
                status_code=409,
            )

        transaction = transaction_model.model_dump()

        if binding:
            upstream_client_id = binding.upstream_client_id
        else:
            # No binding: the transaction was started before bindings were
            # recorded. Resolve the mapping the way /authorize did. Warm the cache
            # from MongoDB first: /authorize loaded it only on the pod that served
            # it, and a cold cache here made _get_upstream_client_id fall back to
            # the raw DCR UUID and the IdP reject it: "OAuth2 client not found".
            # Not needed with a service key, which never reads the mappings.
            if not self._uses_service_key and (dcr_client_id := transaction.get("client_id")):
                await async_get_aries_client_id(dcr_client_id)
            upstream_client_id = self._get_upstream_client_id(transaction)

        # Both modes sign in as a public client: client_id plus PKCE, no secret.
        upstream_client_secret = ""
        token_auth_method = "none"

        oauth_client = AsyncOAuth2Client(
            client_id=upstream_client_id,
            client_secret=upstream_client_secret,
            token_endpoint_auth_method=token_auth_method,
            timeout=_http_timeout_seconds(),
            headers=get_config().http_default_headers.to_dict(),
        )

        try:
            idp_redirect_uri = self._idp_callback_url()
            proxy_code_verifier = transaction.get("proxy_code_verifier")
            token_params: dict[str, Any] = {
                "url": self._upstream_token_endpoint,
                "grant_type": "authorization_code",
                "code": idp_code,
                "redirect_uri": idp_redirect_uri,
                "client_id": upstream_client_id,
            }
            if proxy_code_verifier:
                token_params["code_verifier"] = proxy_code_verifier
            else:
                logger.warning(
                    "Token exchange without code_verifier - PKCE may be required by upstream. "
                    "Ensure OAUTH_FORWARD_PKCE=true and client sends code_challenge."
                )
            if self._extra_token_params:
                token_params.update(self._extra_token_params)

            idp_tokens: dict[str, Any] = await oauth_client.fetch_token(
                **token_params
            )
        except Exception as e:
            logger.error(
                "IdP token exchange failed",
                error=str(e),
                upstream_client_id=upstream_client_id,
            )
            # Exchange failed => the single-use code was not redeemed. Release the
            # claim by restoring the transaction so a legitimate retry can proceed
            # instead of hitting the "invalid transaction" path.
            await self._restore_claimed_transaction(txn_id, transaction_model)
            return HTMLResponse(
                content=create_error_html(
                    error_title="OAuth Error",
                    error_message=f"Token exchange with identity provider failed: {e}",
                ),
                status_code=500,
            )


        # Store code_verifier for PKCE-bound refresh (Aries may require it)
        if proxy_code_verifier:
            idp_tokens["_code_verifier"] = proxy_code_verifier

        # Persist the Aries client_id these tokens were issued for: refresh
        # must use it, and a shared client_id has no mapping to look it up in.
        idp_tokens["_aries_client_id"] = upstream_client_id

        # Resolve user profile via GET /v1/users/me using the freshly obtained
        # bearer token.  The profile's ``id`` field becomes the backend_id for
        # all subsequent audit records.
        has_access_token = bool(idp_tokens.get("access_token"))
        logger.info(
            "oauth_callback_resolving_user_profile",
            upstream_client_id=upstream_client_id,
            has_access_token=has_access_token,
        )
        user_profile = await resolve_user_profile(
            idp_tokens.get("access_token", "")
        )
        if user_profile and user_profile.get("id"):
            resolved_user_id = str(user_profile["id"])
            idp_tokens["_backend_user_id"] = resolved_user_id
            if self._uses_service_key:
                # Service key: every user shares upstream_client_id, so a mapping under it
                # would hold whichever user signed in last. The per-token _backend_user_id
                # above is the identity; the token's backend_id claim is read on tool calls.
                logger.info(
                    "oauth_callback_backend_id_mapping_skipped_service_key",
                    upstream_client_id=upstream_client_id,
                    backend_id=resolved_user_id,
                )
            else:
                set_backend_id(upstream_client_id, resolved_user_id, user_profile)
                logger.info(
                    "oauth_callback_backend_id_stored",
                    upstream_client_id=upstream_client_id,
                    backend_id=resolved_user_id,
                )
        else:
            logger.warning(
                "oauth_callback_user_profile_not_resolved",
                upstream_client_id=upstream_client_id,
                has_access_token=has_access_token,
            )

        # Capture upstream values for observability before any overrides.
        upstream_expires_in_raw = idp_tokens.get("expires_in")
        if upstream_expires_in_raw is not None:
            upstream_expires_in_raw = int(upstream_expires_in_raw)
        upstream_refresh_expires_in_raw = idp_tokens.get("refresh_expires_in")

        # Stash truthful Cognito access token TTL so exchange_authorization_code
        # can restore upstream_token_set.expires_at after parent stores the
        # (overridden) MCP-lifetime value. FastMCP's load_access_token uses
        # expires_at to decide whether to transparently refresh upstream.
        if upstream_expires_in_raw is not None and upstream_expires_in_raw > 0:
            idp_tokens["_real_upstream_expires_in"] = upstream_expires_in_raw
        else:
            idp_tokens["_real_upstream_expires_in"] = _upstream_access_token_seconds()

        # Override expires_in: long-lived MCP access JWT so MCP clients never
        # see a token expiry. Server auto-refreshes upstream Cognito AT
        # transparently via FastMCP's load_access_token flow.
        idp_tokens["expires_in"] = _mcp_access_lifetime_seconds()

        # Override refresh_expires_in: Cognito does not return this field, so
        # parent's exchange_authorization_code would default to a 30-day TTL.
        # Inject our 1-year lifetime so the MCP refresh JWT and storage TTLs
        # match Cognito's actual refresh token lifetime.
        if idp_tokens.get("refresh_token"):
            idp_tokens["refresh_expires_in"] = _mcp_refresh_lifetime_seconds()

        logger.info(
            "oauth_initial_issuance_lifetimes",
            upstream_expires_in=upstream_expires_in_raw,
            upstream_refresh_expires_in=upstream_refresh_expires_in_raw,
            mcp_access_lifetime_seconds=idp_tokens["expires_in"],
            mcp_refresh_lifetime_seconds=idp_tokens.get("refresh_expires_in"),
        )

        client_code = secrets.token_urlsafe(32)
        code_expires_at = int(time.time() + _auth_code_expiry_seconds())

        await self._code_store.put(
            key=client_code,
            value=ClientCode(
                code=client_code,
                client_id=transaction["client_id"],
                redirect_uri=transaction["client_redirect_uri"],
                code_challenge=transaction["code_challenge"],
                code_challenge_method=transaction["code_challenge_method"],
                scopes=transaction["scopes"],
                idp_tokens=idp_tokens,
                expires_at=code_expires_at,
                created_at=time.time(),
            ),
            ttl=_auth_code_expiry_seconds(),
        )

        # Transaction was already atomically claimed (deleted) at the top of this
        # handler, before the IdP code exchange — nothing left to delete here.

        client_redirect_uri = transaction["client_redirect_uri"]
        client_state = transaction["client_state"]
        callback_params = {"code": client_code, "state": client_state}
        separator = "&" if "?" in client_redirect_uri else "?"
        client_callback_url = (
            f"{client_redirect_uri}{separator}{urlencode(callback_params)}"
        )

        response = RedirectResponse(url=client_callback_url, status_code=302)
        if consent_required:
            # The binding is spent; drop it from the browser's cookie, as the
            # parent's callback does.
            self._clear_consent_binding_cookie(response, txn_id)
        return response

    @override
    async def exchange_refresh_token(
        self,
        client: OAuthClientInformationFull,
        refresh_token: RefreshToken,
        scopes: list[str],
    ) -> Any:
        """Refresh token - use upstream_token_set.client_id for pre-registered clients."""
        # Verify FastMCP refresh token and get upstream_token_set (same as parent)
        try:
            refresh_payload = self.jwt_issuer.verify_token(
                refresh_token.token, expected_token_use="refresh"
            )
            refresh_jti = refresh_payload["jti"]
        except Exception as e:
            logger.debug("FastMCP refresh token validation failed", error=str(e))
            raise TokenError("invalid_grant", "Invalid refresh token") from e

        jti_mapping = await self._jti_mapping_store.get(key=refresh_jti)
        if not jti_mapping:
            raise TokenError("invalid_grant", "Refresh token mapping not found")

        upstream_token_set = await self._upstream_token_store.get(
            key=jti_mapping.upstream_token_id
        )
        if not upstream_token_set:
            raise TokenError("invalid_grant", "Upstream token not found")

        if not upstream_token_set.refresh_token:
            raise TokenError("invalid_grant", "Refresh not supported for this token")

        # Use pre-registered client_id for refresh when applicable.
        # The real Aries client_id may differ from the DCR-generated UUID
        # stored in upstream_token_set.client_id. Check persisted mapping first
        # (survives restarts), then in-memory cache, then fall back to raw value.
        if self._is_pre_registered_client(upstream_token_set.client_id):
            persisted_cid = (upstream_token_set.raw_token_data or {}).get(
                "_aries_client_id"
            )
            mapped_cid = get_aries_client_id(upstream_token_set.client_id)
            upstream_client_id = persisted_cid or mapped_cid or upstream_token_set.client_id
            upstream_client_secret = ""
            token_auth_method = "none"
        elif self._uses_service_key:
            legacy_cid = (upstream_token_set.raw_token_data or {}).get("_aries_client_id")
            if legacy_cid and legacy_cid != self._upstream_client_id:
                # Issued to the user's own pre-registered client before the switch to
                # service-key mode. Aries will not accept the service key for it, so
                # refresh it with the client it was issued to.
                logger.info("legacy_client_refresh", upstream_client_id=legacy_cid)
                upstream_client_id = legacy_cid
            else:
                # Service key: refresh with the same client that signed the user in.
                upstream_client_id = self._upstream_client_id
            # Public client either way: client_id plus PKCE, no secret.
            upstream_client_secret = ""
            token_auth_method = "none"
        else:
            raise TokenError(
                "invalid_grant",
                f"Cannot resolve upstream client_id for refresh "
                f"(client_id={upstream_token_set.client_id!r}). "
                f"All clients must be pre-registered when using AriesOAuthProxy.",
            )

        oauth_client = AsyncOAuth2Client(
            client_id=upstream_client_id,
            client_secret=upstream_client_secret,
            token_endpoint_auth_method=token_auth_method,
            timeout=_http_timeout_seconds(),
            headers=get_config().http_default_headers.to_dict(),
        )

        upstream_scopes = self._prepare_scopes_for_upstream_refresh(scopes)

        refresh_params: dict[str, Any] = {"client_id": upstream_client_id}
        if upstream_scopes:
            refresh_params["scope"] = " ".join(upstream_scopes)
        if self._extra_token_params:
            refresh_params.update(self._extra_token_params)

        # PKCE: Aries may require code_verifier on refresh for public clients
        code_verifier = upstream_token_set.raw_token_data.get("_code_verifier")
        if code_verifier:
            refresh_params["code_verifier"] = code_verifier
            logger.debug("Including code_verifier in refresh (PKCE-bound)")
        elif token_auth_method == "none":
            logger.debug(
                "No code_verifier for refresh (PKCE-only client) - upstream may reject"
            )

        try:
            token_response: dict[str, Any] = await oauth_client.refresh_token(
                url=self._upstream_token_endpoint,
                refresh_token=upstream_token_set.refresh_token,
                **refresh_params,
            )
        except Exception as e:
            logger.error("Upstream token refresh failed", error=str(e))
            raise TokenError("invalid_grant", f"Upstream refresh failed: {e}") from e

        # We've done the upstream refresh with the correct pre-registered client_id.
        # Complete the remaining steps (update stored token, issue new JWT) ourselves
        # since the parent's exchange_refresh_token bundles refresh + post-processing.
        return await self._complete_refresh_after_upstream(
            upstream_token_set=upstream_token_set,
            token_response=token_response,
            client=client,
            scopes=scopes,
            refresh_jti=refresh_jti,
            refresh_token=refresh_token,
        )

    async def _complete_refresh_after_upstream(
        self,
        *,
        upstream_token_set: Any,
        token_response: dict[str, Any],
        client: OAuthClientInformationFull,
        scopes: list[str],
        refresh_jti: str,
        refresh_token: RefreshToken,
    ) -> Any:
        """Issue long-lived MCP JWTs after upstream refresh.

        - MCP access JWT: configured long lifetime (default 1y) so clients
          never see expiry.
        - MCP refresh JWT: configured long lifetime (default 1y).
        - upstream_token_set.expires_at: REAL Cognito access TTL (~55 min)
          so FastMCP's load_access_token still triggers transparent upstream
          refresh on each request.
        """
        upstream_expires_in_raw = token_response.get("expires_in")
        upstream_refresh_expires_in_raw = token_response.get("refresh_expires_in")
        upstream_rotated_refresh = (
            token_response.get("refresh_token") is not None
            and token_response.get("refresh_token") != upstream_token_set.refresh_token
        )
        logger.info(
            "oauth_refresh_upstream_response",
            upstream_expires_in=upstream_expires_in_raw,
            upstream_refresh_expires_in=upstream_refresh_expires_in_raw,
            upstream_issued_new_refresh_token=bool(token_response.get("refresh_token")),
            upstream_rotated_refresh_token=upstream_rotated_refresh,
            client_id=client.client_id,
        )

        # Real upstream access token TTL (55 min for Cognito).
        if upstream_expires_in_raw is not None and int(upstream_expires_in_raw) > 0:
            real_upstream_expires_in = int(upstream_expires_in_raw)
        else:
            real_upstream_expires_in = _upstream_access_token_seconds()

        mcp_access_lifetime = _mcp_access_lifetime_seconds()
        mcp_refresh_lifetime = _mcp_refresh_lifetime_seconds()

        upstream_token_set.access_token = token_response["access_token"]
        # Truthful upstream expiry — gates transparent refresh in load_access_token.
        upstream_token_set.expires_at = time.time() + real_upstream_expires_in

        # Upstream RT bookkeeping: only update refresh_token_expires_at when
        # upstream gives us a definitive refresh_expires_in. Never compute a
        # countdown from the previous expiry — that's the shrink-to-zero bug.
        if new_upstream_refresh := token_response.get("refresh_token"):
            if new_upstream_refresh != upstream_token_set.refresh_token:
                upstream_token_set.refresh_token = new_upstream_refresh
            if (
                upstream_refresh_expires_in_raw is not None
                and int(upstream_refresh_expires_in_raw) > 0
            ):
                upstream_token_set.refresh_token_expires_at = (
                    time.time() + int(upstream_refresh_expires_in_raw)
                )

        # Preserve internal fields across refreshes so they survive rotation.
        new_raw = dict(token_response)
        prev_data = upstream_token_set.raw_token_data or {}
        if prev_cv := prev_data.get("_code_verifier"):
            new_raw["_code_verifier"] = prev_cv
        if prev_cid := prev_data.get("_aries_client_id"):
            new_raw["_aries_client_id"] = prev_cid
        if prev_buid := prev_data.get("_backend_user_id"):
            new_raw["_backend_user_id"] = prev_buid
            logger.debug("token_refresh_preserved_backend_user_id")
        new_raw["_real_upstream_expires_in"] = real_upstream_expires_in
        upstream_token_set.raw_token_data = new_raw

        # TTL must cover the longest-lived MCP token that references this record
        # (the access JWT), not just the refresh lifetime — otherwise the store
        # entry is reaped while a valid access token still points at it.
        await self._upstream_token_store.put(
            key=upstream_token_set.upstream_token_id,
            value=upstream_token_set,
            ttl=max(mcp_access_lifetime, mcp_refresh_lifetime),
        )

        new_access_jti = secrets.token_urlsafe(32)
        await self._jti_mapping_store.put(
            key=new_access_jti,
            value=JTIMapping(
                jti=new_access_jti,
                upstream_token_id=upstream_token_set.upstream_token_id,
                created_at=time.time(),
            ),
            ttl=mcp_access_lifetime,
        )

        new_refresh_jti = secrets.token_urlsafe(32)
        new_fastmcp_refresh = self.jwt_issuer.issue_refresh_token(
            client_id=client.client_id or "",
            scopes=scopes,
            jti=new_refresh_jti,
            expires_in=mcp_refresh_lifetime,
        )

        await self._jti_mapping_store.put(
            key=new_refresh_jti,
            value=JTIMapping(
                jti=new_refresh_jti,
                upstream_token_id=upstream_token_set.upstream_token_id,
                created_at=time.time(),
            ),
            ttl=mcp_refresh_lifetime,
        )

        await self._jti_mapping_store.delete(key=refresh_jti)

        await self._refresh_token_store.put(
            key=_hash_token(new_fastmcp_refresh),
            value=RefreshTokenMetadata(
                client_id=client.client_id or "",
                scopes=scopes,
                expires_at=int(time.time()) + mcp_refresh_lifetime,
                created_at=time.time(),
            ),
            ttl=mcp_refresh_lifetime,
        )

        await self._refresh_token_store.delete(key=_hash_token(refresh_token.token))

        new_fastmcp_access = self.jwt_issuer.issue_access_token(
            client_id=client.client_id or "",
            scopes=scopes,
            jti=new_access_jti,
            expires_in=mcp_access_lifetime,
        )

        logger.info(
            "oauth_refresh_completed",
            client_id=client.client_id,
            new_access_jti_prefix=new_access_jti[:8],
            new_refresh_jti_prefix=new_refresh_jti[:8],
            upstream_token_id_prefix=upstream_token_set.upstream_token_id[:8],
            mcp_access_lifetime_seconds=mcp_access_lifetime,
            mcp_refresh_lifetime_seconds=mcp_refresh_lifetime,
            real_upstream_access_seconds=real_upstream_expires_in,
        )

        return OAuthToken(
            access_token=new_fastmcp_access,
            token_type="Bearer",
            expires_in=mcp_access_lifetime,
            refresh_token=new_fastmcp_refresh,
            scope=" ".join(scopes),
        )

    @override
    async def revoke_token(self, token: Any) -> None:
        """Revoke token - skip upstream revocation for pre-registered clients."""
        if isinstance(token, RefreshToken):
            await self._refresh_token_store.delete(key=_hash_token(token.token))
            # For pre-registered clients, skip upstream revocation (no client_secret)
            if self._is_pre_registered_client(token.client_id):
                logger.debug("Skipping upstream revocation for pre-registered client")
                return

        await super().revoke_token(token)
