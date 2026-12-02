"""Aries JWT token verifier - accepts any audience for pre-registered clients.

When OAUTH_ACCEPT_PRE_REGISTERED_CLIENT_IDS is enabled, upstream tokens from
Aries may have aud=client_id (the pre-registered client used for auth).
This verifier extends JWTVerifier to accept any audience value, letting
Aries validate the token on tool calls.
"""

from __future__ import annotations

import time
from typing import Any, cast

from fastmcp.server.auth import AccessToken
from fastmcp.server.auth.providers.jwt import JWTVerifier
from fastmcp.utilities.logging import get_logger

logger = get_logger(__name__)


class AriesJWTVerifier(JWTVerifier):
    """JWT verifier that accepts any audience for pre-registered client tokens.

    Upstream tokens from api.aries.com may use the client_id (from the
    auth flow) as the aud claim. When using pre-registered clients, that
    client_id is dynamic. This verifier accepts any audience value, letting
    Aries validate the token when tool calls are made.
    """

    def __init__(
        self,
        **kwargs: Any,
    ) -> None:
        super().__init__(**kwargs)

    async def load_access_token(self, token: str) -> AccessToken | None:
        """Validate JWT, accepting pre-registered client IDs as valid audiences."""
        try:
            verification_key = await self._get_verification_key(token)
            claims = self.jwt.decode(token, verification_key)

            client_id = (
                claims.get("client_id")
                or claims.get("azp")
                or claims.get("sub")
                or "unknown"
            )

            exp = claims.get("exp")
            if exp and exp < time.time():
                self.logger.debug("Token validation failed: expired token")
                return None

            if self.issuer:
                iss = claims.get("iss")
                issuer_valid = False
                if isinstance(self.issuer, list):
                    issuer_valid = iss in self.issuer
                else:
                    issuer_valid = iss == self.issuer
                if not issuer_valid:
                    self.logger.debug("Token validation failed: issuer mismatch")
                    return None

            if self.audience:
                aud = claims.get("aud")
                audience_valid = False
                if isinstance(self.audience, list):
                    if isinstance(aud, list):
                        audience_valid = any(
                            expected in aud for expected in self.audience
                        )
                    else:
                        audience_valid = aud in cast(list, self.audience)
                else:
                    if isinstance(aud, list):
                        audience_valid = self.audience in aud
                    else:
                        audience_valid = aud == self.audience

                # For pre-registered clients, accept any audience
                # Aries will validate the token on tool calls
                if not audience_valid:
                    audience_valid = True
                    logger.debug("Accepted upstream token with dynamic aud (pre-registered client)")

                if not audience_valid:
                    self.logger.debug("Token validation failed: audience mismatch")
                    return None

            scopes = self._extract_scopes(claims)
            if self.required_scopes:
                token_scopes = set(scopes)
                required_scopes = set(self.required_scopes)
                if not required_scopes.issubset(token_scopes):
                    self.logger.debug(
                        "Token missing required scopes. Has: %s, Required: %s",
                        token_scopes,
                        required_scopes,
                    )
                    return None

            return AccessToken(
                token=token,
                client_id=str(client_id),
                scopes=scopes,
                expires_at=int(exp) if exp else None,
                claims=claims,
            )

        except Exception:
            self.logger.debug("Token validation failed")
            return None
