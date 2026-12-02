"""Passthrough token verifier - no JWKS, no signature verification.

When upstream (e.g. Aries) does not publish JWKS, use this verifier. The proxy
trusts tokens obtained via the OAuth flow; invalid tokens will be rejected by
Aries (401) when tools are called.
"""

from __future__ import annotations

import base64
import json
from typing import Any

from fastmcp.server.auth import AccessToken, TokenVerifier
from fastmcp.utilities.logging import get_logger

logger = get_logger(__name__)


def _decode_jwt_unverified(token: str) -> dict[str, Any] | None:
    """Decode JWT payload without verification. Returns None if not a valid JWT."""
    try:
        parts = token.split(".")
        if len(parts) != 3:
            return None
        payload_b64 = parts[1]
        payload_b64 += "=" * (4 - len(payload_b64) % 4)
        payload_bytes = base64.urlsafe_b64decode(payload_b64)
        return json.loads(payload_bytes.decode())
    except Exception:
        return None


def _extract_scopes(claims: dict[str, Any]) -> list[str]:
    """Extract scopes from JWT claims (scope or scp)."""
    for claim in ["scope", "scp"]:
        if claim in claims:
            val = claims[claim]
            if isinstance(val, str):
                return val.split()
            if isinstance(val, list):
                return val
    return []


class PassthroughTokenVerifier(TokenVerifier):
    """Token verifier that skips JWKS/signature verification.

    Trusts upstream tokens obtained via OAuth flow. Aries will return 401 when
    tools are called with invalid tokens.
    """

    async def verify_token(self, token: str) -> AccessToken | None:
        """Accept token without verification; extract claims if JWT."""
        claims = _decode_jwt_unverified(token)
        if claims:
            client_id = (
                claims.get("client_id")
                or claims.get("azp")
                or claims.get("sub")
                or "unknown"
            )
            scopes = _extract_scopes(claims)
            exp = claims.get("exp")
            return AccessToken(
                token=token,
                client_id=str(client_id),
                scopes=scopes,
                expires_at=int(exp) if exp else None,
                claims=claims,
            )
        # Opaque token - accept and pass through
        return AccessToken(
            token=token,
            client_id="unknown",
            scopes=[],
            expires_at=None,
            claims={"token": token},
        )
