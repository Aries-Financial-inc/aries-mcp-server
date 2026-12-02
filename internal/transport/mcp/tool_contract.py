"""Sanitized tool error/meta contract for MCP tool results (W7 slices 7.1/7.2).

Additive, backward-compatible contract shared by every MCP tool:

* :class:`ToolErrorEnvelope` — the model-facing error shape returned by tool
  error handlers (``safe_tool`` and migrated manual handlers). It preserves the
  legacy ``error``/``message`` keys for one compatibility version and adds a
  typed, sanitized envelope alongside them.
* :class:`SuccessMeta` — reserved ``_meta`` attached to the MCP result via the
  native ``ToolResult.meta`` channel (trace metadata plus separately typed data evidence).

Every model-facing string is passed through the sanitizers so bearer tokens,
cookies, account payloads, raw query strings, full upstream bodies, and
filesystem/stack paths never reach the model.

The error envelope carries no correlation ids (request, trace or upstream
request id) and no upstream URL path. OpenAI's plugin security guidance says
responses must not include diagnostic or internal identifiers the user's
request doesn't need. The ids stay in ``_meta`` (which ChatGPT keeps from the
model), the error log line and both audit sinks, so support can still trace a call.
"""

from __future__ import annotations

import json
import re
from datetime import datetime
from typing import Any, Dict, Literal, Optional, Tuple
from urllib.parse import urlsplit

import httpx
from pydantic import BaseModel, ConfigDict

# Bump only on a non-additive wire-shape change.
SCHEMA_VERSION = "1.0"

# Canonical model-facing failure stages (subplan W7 §Common contracts).
FailureStage = Literal[
    "validation",
    "auth",
    "account_binding",
    "transport",
    "upstream",
    "timeout",
    "rate_limit",
    "contract",
    "tool",
]

FinalStatus = Literal["success", "failure"]


# ---------------------------------------------------------------------------
# Models
# ---------------------------------------------------------------------------


class ToolErrorEnvelope(BaseModel):
    """Sanitized, model-facing error contract. Never carries secrets or bodies."""

    model_config = ConfigDict(extra="forbid")

    schema_version: str = SCHEMA_VERSION
    ok: Literal[False] = False
    code: str
    retryable: bool
    failure_stage: FailureStage
    message_safe: str
    http_status: Optional[int] = None
    details_safe: Optional[Dict[str, Any]] = None


class SuccessMeta(BaseModel):
    """Reserved ``_meta`` attached to tool results (both success and error)."""

    model_config = ConfigDict(extra="forbid")

    schema_version: str = SCHEMA_VERSION
    request_id: str
    tool_name: str
    started_at: str
    duration_ms: int
    retry_count: int
    final_status: FinalStatus
    upstream_request_id: Optional[str] = None
    trace_id: Optional[str] = None
    source: Optional[str] = None
    as_of: Optional[str] = None
    # Retrieval/capture time is not the backend observation time in as_of.
    cache_status: Optional[Literal["hit", "empty_hit", "miss", "coalesced"]] = None
    fetched_at: Optional[str] = None
    completeness: Optional[Dict[str, Any]] = None
    # Upstream attempt accounting. `attempts` is the number of HTTP attempts
    # actually made (`retry_count` is the zero-based index of the last one);
    # `deadline_exhausted` is set only when the logical-call wall-clock budget
    # stopped the retries, so a caller can tell "upstream is still failing"
    # from "we ran out of time".
    attempts: Optional[int] = None
    deadline_exhausted: Optional[bool] = None


# ---------------------------------------------------------------------------
# Sanitizers
# ---------------------------------------------------------------------------

_MAX_MESSAGE_LEN = 300

_UUID_RE = re.compile(
    r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
)
# A path segment immediately following one of these keywords is an id-like value.
_ID_KEYWORDS = {"accounts", "account", "users", "user"}
# Segments that are structural, not identifiers, so they are never redacted.
_STRUCTURAL_SEGMENTS = {
    "me", "history", "positions", "balance", "orders", "preview", "replace", "cancel",
}
_TOKEN_LIKE_RE = re.compile(r"^[A-Za-z0-9._-]{16,}$")

_URL_RE = re.compile(r"https?://[^\s'\"<>]+")

# Credential / header patterns stripped from any free-text message.
_SENSITIVE_PATTERNS: Tuple[Tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"(?i)bearer\s+[A-Za-z0-9._~+/=-]{4,}"), "Bearer [REDACTED]"),
    (
        re.compile(
            r"(?i)\b(authorization|cookie|set-cookie|x-account-id|x-api-key|x-metadata)\b\s*[:=]\s*[^\s,;]+"
        ),
        r"\1: [REDACTED]",
    ),
    (
        re.compile(
            r"(?i)\b(token|secret|password|passwd|api[_-]?key|account[_-]?id"
            r"|access[_-]?token|refresh[_-]?token)\b\s*[:=]\s*[^\s,;&]+"
        ),
        r"\1=[REDACTED]",
    ),
)

# Filesystem paths / stack frames stripped from any free-text message.
_PATH_PATTERNS: Tuple[Tuple[re.Pattern[str], str], ...] = (
    (re.compile(r'File "([^"]+)", line \d+'), 'File "[PATH]", line N'),
    (re.compile(r"(?i)\b[a-z]:\\[^\s'\"]+"), "[PATH]"),
    (
        re.compile(
            r"(/(?:home|usr|var|etc|opt|root|tmp|private|Users|Library|site-packages)/[^\s'\":,]+)"
        ),
        "[PATH]",
    ),
    (re.compile(r"\b[\w./-]+\.py\b"), "[PATH]"),
)


def sanitize_url_path(raw: Optional[str]) -> Optional[str]:
    """Reduce a URL or path to a safe path.

    Drops scheme/host, query string, and fragment, then redacts id-like path
    segments (UUIDs, tokens, or the segment following ``accounts``/``users``).
    Never returns a query string or host.
    """
    if not raw:
        return None
    parts = urlsplit(raw)
    if parts.scheme or parts.netloc:
        path = parts.path
    else:
        path = raw.split("?", 1)[0].split("#", 1)[0]
    if not path:
        return "/"

    out: list[str] = []
    prev = ""
    for seg in path.split("/"):
        redacted = seg
        if seg and seg.lower() not in _STRUCTURAL_SEGMENTS:
            if (
                _UUID_RE.match(seg)
                or prev.lower() in _ID_KEYWORDS
                or (_TOKEN_LIKE_RE.match(seg) and any(c.isdigit() for c in seg))
            ):
                redacted = "{id}"
        out.append(redacted)
        prev = seg
    return "/".join(out)


def sanitize_message(text: Optional[str], max_len: int = _MAX_MESSAGE_LEN) -> Optional[str]:
    """Strip secrets, URLs, bodies, and filesystem/stack paths from free text.

    Also flattens whitespace (collapsing multi-line stack traces) and truncates
    to ``max_len`` so a full upstream body can never be echoed back.
    """
    if text is None:
        return None
    s = str(text)
    # URLs first: replaces host+query with the sanitized path only.
    s = _URL_RE.sub(lambda m: sanitize_url_path(m.group(0)) or "[URL]", s)
    for pat, repl in _SENSITIVE_PATTERNS:
        s = pat.sub(repl, s)
    for pat, repl in _PATH_PATTERNS:
        s = pat.sub(repl, s)
    s = re.sub(r"\s+", " ", s).strip()
    if len(s) > max_len:
        s = s[: max_len - 1].rstrip() + "…"
    return s


# ---------------------------------------------------------------------------
# Classifiers
# ---------------------------------------------------------------------------

# status_code -> (code, failure_stage, retryable, message_safe)
_STATUS_MAP: Dict[int, Tuple[str, FailureStage, bool, str]] = {
    400: ("BAD_REQUEST", "validation", False,
          "The request was rejected as invalid by the upstream service."),
    401: ("AUTH_UNAUTHORIZED", "auth", False,
          "Authentication failed or the credentials are missing or expired."),
    403: ("AUTH_FORBIDDEN", "auth", False, "Access to the requested resource is forbidden."),
    404: ("NOT_FOUND", "upstream", False, "The requested resource was not found."),
    408: ("REQUEST_TIMEOUT", "timeout", True, "The upstream request timed out."),
    409: ("CONFLICT", "contract", False,
          "The request conflicts with the current resource state."),
    422: ("VALIDATION_ERROR", "validation", False, "The request failed upstream validation."),
    429: ("RATE_LIMITED", "rate_limit", True,
          "The request was rate-limited by the upstream service."),
}


def classify_status(status_code: int) -> Tuple[str, FailureStage, bool, str]:
    """Map an HTTP status to (code, failure_stage, retryable, message_safe)."""
    if status_code in _STATUS_MAP:
        return _STATUS_MAP[status_code]
    if 500 <= status_code < 600:
        return (
            f"SERVER_ERROR_{status_code}",
            "upstream",
            True,
            "The upstream service returned a server error.",
        )
    if 400 <= status_code < 500:
        return (
            f"CLIENT_ERROR_{status_code}",
            "upstream",
            False,
            "The upstream service rejected the request.",
        )
    return (
        f"HTTP_{status_code}",
        "upstream",
        False,
        "The upstream service returned an unexpected status.",
    )


def classify_exception(
    exc: BaseException,
) -> Tuple[str, FailureStage, Optional[int], bool, str]:
    """Map an exception to (code, failure_stage, http_status, retryable, message_safe).

    ``TimeoutException`` is checked before the broader ``RequestError`` because
    it is a subclass; ``HTTPStatusError`` is a separate branch of the httpx tree.
    """
    if isinstance(exc, httpx.HTTPStatusError):
        status = exc.response.status_code
        code, stage, retryable, msg = classify_status(status)
        return code, stage, status, retryable, msg
    if isinstance(exc, httpx.TimeoutException):
        return "TIMEOUT", "timeout", None, True, "The request to the upstream service timed out."
    if isinstance(exc, httpx.RequestError):
        return (
            "NETWORK_ERROR",
            "transport",
            None,
            True,
            "A network error occurred contacting the upstream service.",
        )
    # Must sit above the (ValueError, TypeError) test: json.JSONDecodeError is a
    # ValueError subclass, so an upstream 200 carrying a non-JSON body (HTML error
    # page, Cloudflare interstitial, truncated response) would otherwise be
    # reported to the model as "you passed bad arguments" with retryable=False.
    if isinstance(exc, json.JSONDecodeError):
        return (
            "UPSTREAM_PAYLOAD_ERROR",
            "upstream",
            None,
            True,
            "The upstream service returned a response that was not valid JSON.",
        )
    if isinstance(exc, (ValueError, TypeError)):
        msg = sanitize_message(str(exc)) or "Invalid input."
        return "VALIDATION_ERROR", "validation", None, False, msg
    msg = sanitize_message(str(exc)) or "An unexpected error occurred."
    return "TOOL_ERROR", "tool", None, False, msg


# ---------------------------------------------------------------------------
# Builders
# ---------------------------------------------------------------------------


def build_error_envelope(
    *,
    exc: Optional[BaseException] = None,
    http_meta: Any = None,
    code: Optional[str] = None,
    failure_stage: Optional[FailureStage] = None,
    retryable: Optional[bool] = None,
    http_status: Optional[int] = None,
    message_safe: Optional[str] = None,
    details_safe: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Build the sanitized error dict returned to the model.

    ``http_meta`` (an ``HttpCallMetadata``) is used only for the http status and
    the attempt count. Correlation ids and the upstream URL path are left out on
    purpose (see the module docstring). When the transport retried,
    ``details_safe`` carries the attempt count (plan 41/22 F1).
    """
    if exc is not None:
        c, stage, status, retry, msg = classify_exception(exc)
        code = code or c
        failure_stage = failure_stage or stage
        http_status = http_status if http_status is not None else status
        retryable = retry if retryable is None else retryable
        message_safe = message_safe or msg

    code = code or "TOOL_ERROR"
    failure_stage = failure_stage or "tool"
    retryable = bool(retryable) if retryable is not None else False
    message_safe = message_safe or "An unexpected error occurred."

    if http_meta is not None:
        if http_status is None:
            http_status = getattr(http_meta, "http_status", None)
        attempts = getattr(http_meta, "attempts", None)
        if details_safe is None and isinstance(attempts, int) and attempts > 1:
            details_safe = {"attempts": attempts}  # only when the transport retried

    envelope = ToolErrorEnvelope(
        code=code,
        retryable=retryable,
        failure_stage=failure_stage,
        message_safe=message_safe,
        http_status=http_status,
        details_safe=details_safe,
    )
    payload = envelope.model_dump(exclude_none=True)

    # Backward-compatible legacy keys (one compatibility version). The old `url`
    # key and raw upstream body are intentionally dropped — they leaked secrets.
    payload["error"] = f"HTTP {http_status}" if http_status is not None else code
    payload["message"] = message_safe
    return payload


def build_success_meta(
    *,
    request_id: str,
    trace_id: Optional[str],
    tool_name: str,
    started_at: datetime,
    ended_at: datetime,
    retry_count: int,
    final_status: FinalStatus,
    upstream_request_id: Optional[str] = None,
    source: Optional[str] = None,
    as_of: Optional[str] = None,
    cache_status: Optional[str] = None,
    fetched_at: Optional[str] = None,
    completeness: Optional[Dict[str, Any]] = None,
    attempts: Optional[int] = None,
    deadline_exhausted: Optional[bool] = None,
) -> Dict[str, Any]:
    """Build the reserved ``_meta`` dict for a completed tool call.

    ``duration_ms`` is derived purely from the two timestamps, so it is exact
    under an injected clock.
    """
    duration_ms = int(round((ended_at - started_at).total_seconds() * 1000))
    if duration_ms < 0:
        duration_ms = 0
    meta = SuccessMeta(
        request_id=request_id,
        trace_id=trace_id,
        tool_name=tool_name,
        started_at=started_at.isoformat().replace("+00:00", "Z"),
        duration_ms=duration_ms,
        retry_count=retry_count,
        final_status=final_status,
        upstream_request_id=upstream_request_id,
        source=source,
        as_of=as_of,
        cache_status=cache_status,
        fetched_at=fetched_at,
        completeness=completeness,
        attempts=attempts,
        deadline_exhausted=deadline_exhausted,
    )
    return meta.model_dump(exclude_none=True)
