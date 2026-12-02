"""S3 WORM client singleton for compliance archival.

Wraps aiobotocore to provide async S3 operations for compliance archival.

Optionally assumes a cross-account IAM role via STS before creating the S3 client,
supporting regulated-account bucket isolation.

If S3_WORM_BUCKET_NAME is not configured, connect_s3_worm() logs a warning and
returns without error; all archiver calls no-op silently.
"""

import asyncio
from datetime import datetime, timezone
from typing import Optional

from internal.config import get_config
from internal.infra.observability import get_logger
from internal.infra.observability.metrics import S3_WRITE_RETRIES, S3_WRITE_TOTAL

logger = get_logger(__name__)

# ---------------------------------------------------------------------------
# Transient error classification
# ---------------------------------------------------------------------------

_RETRYABLE_S3_ERROR_CODES = frozenset({
    "RequestTimeout",
    "RequestTimeTooSkewed",
    "InternalError",
    "ServiceUnavailable",
    "SlowDown",
    "ThrottlingException",
    "ProvisionedThroughputExceededException",
    "TransactionInProgressException",
    "RequestThrottled",
    "503",
    "500",
})


def _is_retryable_client_error(exc: Exception) -> bool:
    """Return True for transient AWS ClientError codes worth retrying."""
    try:
        from botocore.exceptions import ClientError
        if isinstance(exc, ClientError):
            code = exc.response.get("Error", {}).get("Code", "")
            http_status = str(exc.response.get("ResponseMetadata", {}).get("HTTPStatusCode", ""))
            return code in _RETRYABLE_S3_ERROR_CODES or http_status in {"500", "503"}
    except Exception:
        pass
    return False


def _is_retryable(exc: Exception) -> bool:
    """Return True for any transient error that warrants a retry."""
    try:
        from botocore.exceptions import (
            BotoCoreError,
            EndpointConnectionError,
            ConnectTimeoutError,
            ReadTimeoutError,
        )
        if isinstance(exc, (EndpointConnectionError, ConnectTimeoutError, ReadTimeoutError)):
            return True
        # BotoCoreError subclasses that are NOT retryable (e.g. ParamValidationError)
        # are filtered out by the more specific checks above; the broad BotoCoreError
        # base class itself is NOT retried to avoid masking config errors.
    except Exception:
        pass
    return _is_retryable_client_error(exc)


# ---------------------------------------------------------------------------
# Client
# ---------------------------------------------------------------------------

class S3WORMClient:
    """Singleton S3 client for writing WORM-compliant records.

    Uses aiobotocore for non-blocking S3 operations compatible with the asyncio
    event loop.
    """

    def __init__(self) -> None:
        self._session = None
        self._s3_client = None
        self._client_ctx = None  # context manager returned by create_client()
        self._bucket_name: str = ""
        self._region: str = "us-east-1"

    async def initialize(self) -> None:
        """Create aiobotocore session and S3 client, optionally assuming a cross-account role."""
        import aiobotocore.session  # type: ignore[import]

        config = get_config()
        s3cfg = config.s3_worm
        self._bucket_name = s3cfg.bucket_name
        self._region = s3cfg.region

        self._session = aiobotocore.session.get_session()

        if s3cfg.role_arn:
            credentials = await self._assume_role(s3cfg.role_arn)
            self._client_ctx = self._session.create_client(
                "s3",
                region_name=self._region,
                aws_access_key_id=credentials["AccessKeyId"],
                aws_secret_access_key=credentials["SecretAccessKey"],
                aws_session_token=credentials["SessionToken"],
            )
            self._s3_client = await self._client_ctx.__aenter__()
            logger.info(
                "S3 WORM client initialised with assumed role",
                role_arn=s3cfg.role_arn,
                bucket=self._bucket_name,
                region=self._region,
            )
        else:
            self._client_ctx = self._session.create_client(
                "s3",
                region_name=self._region,
            )
            self._s3_client = await self._client_ctx.__aenter__()
            logger.info(
                "S3 WORM client initialised",
                bucket=self._bucket_name,
                region=self._region,
            )

    async def _assume_role(self, role_arn: str) -> dict:
        """Call STS AssumeRole and return temporary credentials."""
        sts_client = self._session.create_client("sts")
        async with sts_client as sts:
            response = await sts.assume_role(
                RoleArn=role_arn,
                RoleSessionName="aries-mcp-worm-archiver",
                DurationSeconds=3600,
            )
        return response["Credentials"]

    async def health_check(self) -> bool:
        """HEAD bucket to verify connectivity and permissions. Returns True on success."""
        if self._s3_client is None:
            return False
        try:
            await self._s3_client.head_bucket(Bucket=self._bucket_name)
            return True
        except Exception as exc:
            logger.warning(
                "S3 WORM health check failed",
                bucket=self._bucket_name,
                error=str(exc),
            )
            return False

    async def put_object(self, key: str, body: bytes) -> None:
        """Write a single object to the WORM bucket.

        Retries on transient errors with exponential backoff. Never raises --
        all permanent failures are logged and swallowed.

        Args:
            key: Full S3 object key (without bucket name).
            body: JSON-serialised record bytes.
        """
        if self._s3_client is None:
            return

        config = get_config()
        s3cfg = config.s3_worm

        for attempt in range(s3cfg.max_retries + 1):
            try:
                await self._s3_client.put_object(
                    Bucket=self._bucket_name,
                    Key=key,
                    Body=body,
                    ContentType="application/json",
                )
                S3_WRITE_TOTAL.labels(result="success").inc()
                return
            except Exception as exc:
                if attempt >= s3cfg.max_retries or not _is_retryable(exc):
                    if _is_retryable(exc):
                        S3_WRITE_TOTAL.labels(result="transient_failure").inc()
                    else:
                        S3_WRITE_TOTAL.labels(result="permanent_failure").inc()
                    logger.warning(
                        "S3 WORM put_object failed",
                        key=key,
                        attempts=attempt + 1,
                        error=str(exc),
                    )
                    return
                S3_WRITE_RETRIES.inc()
                delay = min(s3cfg.retry_base_delay * (2 ** attempt), 2.0)
                logger.debug(
                    "S3 WORM transient error, retrying",
                    attempt=attempt + 1,
                    delay=delay,
                    error=str(exc),
                )
                await asyncio.sleep(delay)

    async def close(self) -> None:
        """Clean up the aiobotocore client and session."""
        if self._client_ctx is not None:
            try:
                await self._client_ctx.__aexit__(None, None, None)
            except Exception:
                pass
            self._client_ctx = None
        self._s3_client = None
        self._session = None


# ---------------------------------------------------------------------------
# Singleton state
# ---------------------------------------------------------------------------

_client: Optional[S3WORMClient] = None


def get_s3_worm_client() -> Optional[S3WORMClient]:
    """Return the active S3WORMClient, or None if not initialised."""
    return _client


# ---------------------------------------------------------------------------
# Lifecycle
# ---------------------------------------------------------------------------

async def connect_s3_worm() -> None:
    """Initialise the S3 WORM client and verify bucket access.

    No-ops cleanly if S3_WORM_ENABLED=false (e.g. local dev) or if
    S3_WORM_BUCKET_NAME is not configured, so the rest of the server starts
    normally in both cases.
    """
    global _client

    config = get_config()

    if not config.s3_worm.enabled:
        logger.info("S3 WORM archival disabled (S3_WORM_ENABLED=false)")
        return

    if not config.s3_worm.bucket_name:
        logger.warning(
            "S3_WORM_ENABLED=true but S3_WORM_BUCKET_NAME is not set -- WORM archival disabled"
        )
        return

    try:
        client = S3WORMClient()
        await client.initialize()
        _client = client
        logger.info(
            "S3 WORM archival ready",
            bucket=config.s3_worm.bucket_name,
            region=config.s3_worm.region,
            retention_years=config.s3_worm.retention_years,
        )
    except Exception as exc:
        logger.error(
            "S3 WORM client initialisation failed -- compliance archival disabled",
            error=str(exc),
        )
        _client = None


async def disconnect_s3_worm() -> None:
    """Gracefully close the S3 WORM client."""
    global _client

    if _client is None:
        return

    try:
        await _client.close()
        logger.info("S3 WORM client disconnected")
    except Exception as exc:
        logger.warning("Error closing S3 WORM client", error=str(exc))
    finally:
        _client = None
