"""Resolve backend user profile by calling GET /v1/users/me on the Aries API.

After a successful OAuth token exchange, this module calls
``GET {FINANCE_API_BASE_URL}/v1/users/me`` with the freshly obtained bearer
token.  The response contains the full user profile; the ``id`` field becomes
the ``backend_id`` for all subsequent audit records.

All errors are logged and swallowed so the OAuth flow is never interrupted.
"""

from __future__ import annotations

import asyncio
import time
from typing import Any, Dict, Optional

import requests

from internal.config import get_config
from internal.infra.observability import get_logger

logger = get_logger(__name__)

_USERS_ME_PATH = "/v1/users/me"
_HTTP_TIMEOUT_SECONDS = 10


def _call_users_me(url: str, access_token: str) -> requests.Response:
    """Synchronous HTTP GET to /v1/users/me."""
    return requests.get(
        url,
        headers={"Authorization": f"Bearer {access_token}"},
        timeout=_HTTP_TIMEOUT_SECONDS,
    )


async def resolve_user_profile(access_token: str) -> Optional[Dict[str, Any]]:
    """Call /v1/users/me and return the full user profile dict, or None on failure.

    Returns ``None`` immediately when:
      - ``FINANCE_API_BASE_URL`` is not configured.
      - ``access_token`` is empty.

    The returned dict contains at minimum::

        {
            "id": 127,              # this becomes backend_id
            "email": "...",
            "email_verified": ...,
            "primary_phone_number": "...",
            "country": "...",
            "plaid_status": "...",
            "avatar_url": "...",
            "created_at": "...",
            "updated_at": "...",
        }
    """
    logger.info("user_profile_resolve_started")

    base_url = get_config().finance_api.base_url
    if not base_url:
        logger.info(
            "user_profile_resolve_skipped",
            reason="FINANCE_API_BASE_URL not set",
        )
        return None

    if not access_token:
        logger.info(
            "user_profile_resolve_skipped",
            reason="empty access_token",
        )
        return None

    url = f"{base_url.rstrip('/')}{_USERS_ME_PATH}"

    logger.info(
        "user_profile_resolve_calling_api",
        url=url,
        token_length=len(access_token),
    )

    start = time.monotonic()
    try:
        response = await asyncio.to_thread(_call_users_me, url, access_token)

        elapsed_ms = round((time.monotonic() - start) * 1000)

        logger.info(
            "user_profile_resolve_api_response",
            status_code=response.status_code,
            elapsed_ms=elapsed_ms,
        )

        if response.status_code >= 400:
            body_preview = response.text[:500] if response.text else ""
            logger.warning(
                "user_profile_resolve_error_response",
                status_code=response.status_code,
                elapsed_ms=elapsed_ms,
                body_preview=body_preview,
            )
            return None

        profile = response.json()

        if not profile.get("id"):
            logger.warning(
                "user_profile_resolve_missing_id",
                status_code=response.status_code,
                elapsed_ms=elapsed_ms,
            )
            return None

        logger.info(
            "user_profile_resolve_success",
            backend_id=str(profile["id"]),
            elapsed_ms=elapsed_ms,
        )
        return profile

    except requests.exceptions.Timeout as exc:
        elapsed_ms = round((time.monotonic() - start) * 1000)
        logger.error(
            "user_profile_resolve_timeout",
            error=str(exc),
            elapsed_ms=elapsed_ms,
            timeout_seconds=_HTTP_TIMEOUT_SECONDS,
            url=url,
        )
        return None

    except Exception as exc:
        elapsed_ms = round((time.monotonic() - start) * 1000)
        logger.error(
            "user_profile_resolve_failed",
            error=str(exc),
            error_type=type(exc).__name__,
            elapsed_ms=elapsed_ms,
            url=url,
        )
        return None
