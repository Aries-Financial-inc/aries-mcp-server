"""Prediction order reads and actions for the public MCP, with an explicit account_id.

Ported from the voicebot prediction order implementation and checked against the
pred service's upstream behaviour. Differences from those sources:

* ``account_id`` is an explicit argument on every call and is sent as the
  ``accountId`` query or body value. There is no trusted account context here.
* The staging gate and the bearer / feature-flag gates are not applied. The lead
  owns that policy.
* ``api_request`` in this repo does not retry, and no code here retries. Each
  mutation is sent once.
* Failures are raised as :class:`PredictionOrderError`, a ``ValueError`` whose
  text is ``"CODE: safe message"``. ``safe_tool`` classifies every ValueError as
  VALIDATION_ERROR, so the upstream or local code survives only as the message
  prefix.

Plain Python: registration lives in ``tools_prediction_orders.py``.
"""

from __future__ import annotations

import base64
import hashlib
import json
import re
from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Any, Optional
from urllib.parse import quote
from uuid import UUID

import httpx

from .tool_contract import classify_status
from .tools_common import api_request

ORDER_STATES = frozenset(
    {
        "pending_new",
        "new",
        "partially_filled",
        "filled",
        "canceled",
        "rejected",
        "expired",
        "done_for_day",
        "unknown",
    }
)
_OPEN_STATUS_KEYWORD = "open"
_ACTIONABLE_STATES = frozenset({"pending_new", "new", "partially_filled"})
_CERTAINTY_VALUES = frozenset({"certain", "unknown_unacked", "unknown_gap", "unknown_store_lost"})
_PENDING_ACTIONS = frozenset({"replace", "cancel"})
_OUTCOMES = frozenset({"YES", "NO"})
_ORDER_TYPES = frozenset({"limit", "stop_limit"})
_TIME_IN_FORCE = frozenset({"day", "gtc", "ioc", "fok", "gtd"})
_MASS_CANCEL_STATUSES = frozenset({"pending", "accepted", "rejected", "not_sent"})
_ORDER_REQUIRED_FIELDS = (
    "orderId",
    "accountId",
    "symbol",
    "outcome",
    "side",
    "orderType",
    "timeInForce",
    "quantity",
    "workingQuantity",
    "state",
    "cumQty",
    "leavesQty",
    "avgPx",
    "createdAt",
    "updatedAt",
)

_LIMIT_MAX = 200
_DETAIL_PAGE_DEFAULT = 100
_DETAIL_PAGE_MAX = 500
_DETAIL_OUTPUT_MAX_BYTES = 450_000
_RESULT_MAX_BYTES = 512_000
_IDEMPOTENCY_KEY_MAX = 255

_UPSTREAM_CODE_RE = re.compile(r"[A-Z][A-Z0-9_]{0,79}")
_DECIMAL_RE = re.compile(r"[0-9]+(?:\.[0-9]+)?|\.[0-9]+")

ORDER_HEADERS = [
    "Order ID",
    "Symbol",
    "Contract",
    "Outcome",
    "Side",
    "Order Type",
    "Submitted Qty",
    "Working Qty",
    "Submitted Price",
    "Working Price",
    "Filled Qty",
    "Remaining Qty",
    "Average Fill",
    "Time in Force",
    "State",
    "Pending Action",
    "Certainty",
    "Updated At",
]

MASS_CANCEL_HEADERS = [
    "Request ID",
    "Scope",
    "Symbol",
    "Outcome",
    "Status",
    "Affected Count",
    "Requested By",
    "Created At",
    "Sent At",
    "Answered At",
    "Reject Reason",
]


class PredictionOrderError(ValueError):
    """A validation or upstream failure. ``str()`` is ``"CODE: safe message"``."""

    def __init__(self, code: str, message: str, *, retryable: bool = False) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code
        self.retryable = retryable


# ---------------------------------------------------------------------------
# Input validation
# ---------------------------------------------------------------------------


def _control_free(text: str) -> bool:
    return not any(ord(c) < 32 or ord(c) == 127 for c in text)


def _account_id(value: Any) -> str:
    if not isinstance(value, str) or not value.strip():
        raise PredictionOrderError("INVALID_ACCOUNT", "account_id is required.")
    text = value.strip()
    if not _control_free(text):
        raise PredictionOrderError("INVALID_ACCOUNT", "account_id contains invalid characters.")
    return text


def _uuid(value: Any, name: str) -> str:
    """Return the canonical lowercase UUID text, or reject the value."""
    if not isinstance(value, str) or not value.strip():
        raise PredictionOrderError("INVALID_ID", f"{name} is required.")
    try:
        return str(UUID(value.strip()))
    except ValueError:
        raise PredictionOrderError("INVALID_ID", f"{name} must be a UUID.") from None


def _limit(value: Any) -> Optional[int]:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise PredictionOrderError("INVALID_LIMIT", "limit must be a positive integer.")
    return min(value, _LIMIT_MAX)


def _optional_text(value: Any, name: str) -> Optional[str]:
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip() or not _control_free(value.strip()):
        raise PredictionOrderError("INVALID_FILTER", f"{name} must be a non-empty value.")
    return value.strip()


def _status_filter(value: Any) -> Optional[str]:
    """``open`` or a comma-separated list of order states, as the upstream documents."""
    if value is None:
        return None
    parts = [part.strip() for part in value.split(",")] if isinstance(value, str) else []
    allowed = ORDER_STATES | {_OPEN_STATUS_KEYWORD}
    if not parts or any(part not in allowed for part in parts):
        raise PredictionOrderError(
            "INVALID_STATUS",
            "status must be 'open' or a comma-separated list of: "
            + ", ".join(sorted(ORDER_STATES))
            + ".",
        )
    return ",".join(parts)


def _parse_timestamp(text: str) -> Optional[datetime]:
    try:
        parsed = datetime.fromisoformat(text[:-1] + "+00:00" if text.endswith("Z") else text)
    except ValueError:
        return None
    return parsed if parsed.tzinfo is not None else None


def _timestamp_text(value: Any, name: str, code: str = "INVALID_ORDER") -> str:
    if not isinstance(value, str) or not value.strip() or _parse_timestamp(value.strip()) is None:
        raise PredictionOrderError(code, f"{name} must be an RFC3339 timestamp with a timezone.")
    return value.strip()


def _decimal_text(value: Any, name: str) -> str:
    """A positive decimal string: digits with an optional fraction, no sign or exponent."""
    text = value.strip() if isinstance(value, str) else ""
    if not _DECIMAL_RE.fullmatch(text) or Decimal(text) <= 0:
        raise PredictionOrderError("INVALID_ORDER", f"{name} must be a positive decimal string.")
    return text


def _choice(value: Any, allowed: frozenset[str], name: str, *, upper: bool = False) -> str:
    text = value.strip() if isinstance(value, str) else ""
    text = text.upper() if upper else text.lower()
    if text not in allowed:
        raise PredictionOrderError(
            "INVALID_ORDER", f"{name} must be one of: {', '.join(sorted(allowed))}."
        )
    return text


def _required_text(value: Any, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise PredictionOrderError("INVALID_ORDER", f"{name} is required.")
    return value.strip()


def _idempotency_key(value: Any) -> str:
    if not isinstance(value, str) or not value.strip():
        raise PredictionOrderError("IDEMPOTENCY_KEY_REQUIRED", "idempotency_key is required.")
    if len(value.strip()) > _IDEMPOTENCY_KEY_MAX or any(ord(c) < 32 or ord(c) > 126 for c in value):
        raise PredictionOrderError("INVALID_IDEMPOTENCY_KEY", "idempotency_key is invalid.")
    return value.strip()


def _query(**values: Any) -> dict[str, Any]:
    return {key: value for key, value in values.items() if value is not None}


def _detail_limit(value: Any) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= _DETAIL_PAGE_MAX:
        raise PredictionOrderError(
            "INVALID_DETAIL_LIMIT", f"detail_limit must be between 1 and {_DETAIL_PAGE_MAX}."
        )
    return value


def _place_body(
    account_id: str,
    symbol: Any,
    outcome: Any,
    side: Any,
    order_type: Any,
    time_in_force: Any,
    quantity: Any,
    price: Any,
    stop_price: Any,
    expire_time: Any,
    client_order_ref: Any,
) -> dict[str, Any]:
    symbol_text = _required_text(symbol, "symbol")
    outcome_text = _choice(outcome, _OUTCOMES, "outcome", upper=True)
    side_text = side.strip().lower() if isinstance(side, str) else ""
    if side_text != "buy":
        raise PredictionOrderError(
            "INVALID_ORDER", "side must be buy; sell is not enabled for prediction orders."
        )
    order_type_text = _choice(order_type, _ORDER_TYPES, "order_type")
    tif_text = _choice(time_in_force, _TIME_IN_FORCE, "time_in_force")
    quantity_text = _decimal_text(quantity, "quantity")
    if price is None:
        raise PredictionOrderError(
            "INVALID_ORDER", "price is required for limit and stop_limit orders."
        )
    price_text = _decimal_text(price, "price")
    stop_text = None if stop_price is None else _decimal_text(stop_price, "stop_price")
    if order_type_text == "stop_limit" and stop_text is None:
        raise PredictionOrderError("INVALID_ORDER", "stop_price is required for stop_limit orders.")
    expire_text = None if expire_time is None else _timestamp_text(expire_time, "expire_time")
    if tif_text == "gtd" and expire_text is None:
        raise PredictionOrderError(
            "INVALID_ORDER", "expire_time is required when time_in_force is gtd."
        )
    ref_text = None
    if client_order_ref is not None:
        ref_text = _required_text(client_order_ref, "client_order_ref")

    body: dict[str, Any] = {
        "accountId": account_id,
        "symbol": symbol_text,
        "outcome": outcome_text,
        "side": side_text,
        "orderType": order_type_text,
        "timeInForce": tif_text,
        "quantity": quantity_text,
        "price": price_text,
    }
    if stop_text is not None:
        body["stopPx"] = stop_text
    if expire_text is not None:
        body["expireTime"] = expire_text
    if ref_text is not None:
        body["clientOrderRef"] = ref_text
    return body


# ---------------------------------------------------------------------------
# Upstream envelope and contract checks
# ---------------------------------------------------------------------------


def _unknown_outcome_hint(placement: bool) -> str:
    if placement:
        return (
            "Read the account's orders before retrying; a placement retry must reuse the "
            "original idempotency key and identical terms."
        )
    return "Read the account's orders before retrying."


def _unwrap(
    response: httpx.Response, *, mutation: bool = False, placement: bool = False
) -> dict[str, Any]:
    """Return the ``data`` object of a ``{success, data}`` envelope, or raise.

    Upstream message text is never echoed: it can carry account or order values.
    Only fixed, code-derived text reaches the caller.
    """
    status = response.status_code
    try:
        body: Any = response.json()
    except (ValueError, UnicodeError):
        if status < 400:
            raise PredictionOrderError(
                "UPSTREAM_PAYLOAD_ERROR",
                "The prediction API returned invalid JSON.",
                retryable=not mutation,
            ) from None
        body = {}

    rejected = isinstance(body, dict) and body.get("success") is False
    if status >= 400 or rejected:
        error = body.get("error") if isinstance(body, dict) else None
        error = error if isinstance(error, dict) else {}
        raw_code = error.get("code")
        code, _stage, retryable, message = classify_status(status)
        if status < 400:
            # A 2xx carrying success=false: the upstream rejected the request.
            code, retryable, message = (
                "PREDICTION_REQUEST_REJECTED",
                False,
                ("The prediction API rejected the request."),
            )
        if isinstance(raw_code, str) and _UPSTREAM_CODE_RE.fullmatch(raw_code):
            code = raw_code
        next_step: Optional[str] = None
        if mutation:
            retryable = False
            known_not_sent = (status == 429 and code == "ORDER_ENTRY_AT_CAPACITY") or (
                status == 503 and code == "ORDER_ENTRY_UNAVAILABLE"
            )
            if known_not_sent:
                retryable = True
                next_step = (
                    "Nothing was sent. Retry later using the same idempotency key."
                    if placement
                    else "Nothing was sent. Retry later."
                )
            unknown = (status >= 500 and code != "ORDER_ENTRY_UNAVAILABLE") or code in {
                "ORDER_OUTCOME_UNKNOWN",
                "REQUEST_OUTCOME_UNKNOWN",
            }
            if unknown:
                message = "The request outcome is unknown; it may have reached the venue."
                next_step = _unknown_outcome_hint(placement)
        elif retryable:
            next_step = "Retrying may succeed."
        text = f"{message} {next_step}" if next_step else message
        raise PredictionOrderError(code, text, retryable=retryable)

    if (
        not isinstance(body, dict)
        or body.get("success") is not True
        or not isinstance(body.get("data"), dict)
    ):
        raise _contract_error(mutation)
    return dict(body["data"])


def _contract_error(mutation: bool) -> PredictionOrderError:
    message = "The prediction API returned malformed order data."
    if mutation:
        message += " The request outcome is unknown; check the account's orders before retrying."
    return PredictionOrderError("UPSTREAM_CONTRACT_ERROR", message, retryable=not mutation)


def _assert_account(item: dict[str, Any], account_id: str) -> None:
    returned = item.get("accountId")
    if returned is not None and returned != account_id:
        raise PredictionOrderError(
            "UPSTREAM_ACCOUNT_MISMATCH", "The prediction API returned data for a different account."
        )


def _assert_order_identity(order: dict[str, Any], account_id: str, order_id: str) -> None:
    _assert_account(order, account_id)
    if order.get("orderId") != order_id:
        raise PredictionOrderError(
            "UPSTREAM_ORDER_MISMATCH",
            "The prediction API returned a different order than requested.",
        )


def _checked_order(order: Any, *, mutation: bool = False) -> dict[str, Any]:
    if not isinstance(order, dict) or any(field not in order for field in _ORDER_REQUIRED_FIELDS):
        raise _contract_error(mutation)
    if not all(isinstance(order[field], str) for field in ("orderId", "accountId", "state")):
        raise _contract_error(mutation)
    return order


def _dict_list(data: dict[str, Any], key: str, *, mutation: bool = False) -> list[dict[str, Any]]:
    items = data.get(key) or []
    if not isinstance(items, list) or not all(isinstance(item, dict) for item in items):
        raise _contract_error(mutation)
    return items


def _next_cursor(data: dict[str, Any], *, mutation: bool = False) -> Optional[str]:
    cursor = data.get("nextCursor")
    if cursor is not None and not isinstance(cursor, str):
        raise _contract_error(mutation)
    return cursor


def _checked_order_page(data: dict[str, Any], account_id: str) -> dict[str, Any]:
    orders = _dict_list(data, "orders")
    for order in orders:
        _checked_order(order)
        _assert_account(order, account_id)
    _next_cursor(data)
    return data


def _order_detail(data: dict[str, Any], *, mutation: bool = False) -> dict[str, Any]:
    order = _checked_order(data.get("order"), mutation=mutation)
    reports = data.get("reports")
    if not isinstance(reports, list) or not all(isinstance(r, dict) for r in reports):
        raise _contract_error(mutation)
    events = data.get("events") or []
    if not isinstance(events, list) or not all(isinstance(e, dict) for e in events):
        raise _contract_error(mutation)
    return {"order": order, "reports": reports, "events": events}


def _checked_mass_cancel(item: Any, account_id: str, *, mutation: bool = False) -> dict[str, Any]:
    if not isinstance(item, dict) or not isinstance(item.get("massCancelId"), str):
        raise _contract_error(mutation)
    if not isinstance(item.get("status"), str):
        raise _contract_error(mutation)
    _assert_account(item, account_id)
    return item


def _checked_mass_cancel_page(data: dict[str, Any], account_id: str) -> dict[str, Any]:
    items = data.get("massCancels")
    if not isinstance(items, list):
        raise _contract_error(False)
    for item in items:
        _checked_mass_cancel(item, account_id)
    _next_cursor(data)
    return data


# ---------------------------------------------------------------------------
# Detail cursor (opaque, scoped to account, order and the captured snapshot)
# ---------------------------------------------------------------------------


def _cursor_scope(account_id: str, order_id: str) -> str:
    return hashlib.sha256(f"{account_id}\0{order_id}".encode()).hexdigest()[:24]


def _snapshot_fingerprint(detail: dict[str, Any]) -> str:
    canonical = json.dumps(
        detail, ensure_ascii=False, separators=(",", ":"), sort_keys=True
    ).encode()
    return hashlib.sha256(canonical).hexdigest()


def _detail_cursor(
    account_id: str, order_id: str, fingerprint: str, reports_offset: int, events_offset: int
) -> str:
    raw = json.dumps(
        {
            "s": _cursor_scope(account_id, order_id),
            "f": fingerprint,
            "r": reports_offset,
            "e": events_offset,
        },
        separators=(",", ":"),
        sort_keys=True,
    ).encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def _parse_detail_cursor(
    cursor: Optional[str], account_id: str, order_id: str, fingerprint: str
) -> tuple[int, int]:
    if not cursor:
        return 0, 0
    try:
        padded = cursor + "=" * (-len(cursor) % 4)
        value = json.loads(base64.urlsafe_b64decode(padded).decode())
        if (
            set(value) != {"s", "f", "r", "e"}
            or value["s"] != _cursor_scope(account_id, order_id)
            or value["f"] != fingerprint
        ):
            raise ValueError
        reports_offset, events_offset = int(value["r"]), int(value["e"])
        if reports_offset < 0 or events_offset < 0:
            raise ValueError
        return reports_offset, events_offset
    except (ValueError, TypeError, KeyError, json.JSONDecodeError, UnicodeError):
        raise PredictionOrderError(
            "STALE_DETAIL_CURSOR",
            "detail_cursor is invalid or the captured order snapshot changed; restart pagination.",
        ) from None


def _bounded_detail_page(
    order: dict[str, Any],
    reports: list[dict[str, Any]],
    events: list[dict[str, Any]],
    report_offset: int,
    event_offset: int,
    limit: int,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Slice one page, then trim it until the serialized output fits the size cap."""
    page_reports = reports[report_offset : report_offset + limit]
    page_events = events[event_offset : event_offset + limit]
    while True:
        size = len(
            json.dumps(
                {"order": order, "reports": page_reports, "events": page_events},
                ensure_ascii=False,
                separators=(",", ":"),
            ).encode()
        )
        if size <= _DETAIL_OUTPUT_MAX_BYTES:
            return page_reports, page_events
        if len(page_events) >= len(page_reports) and page_events:
            page_events.pop()
        elif page_reports:
            page_reports.pop()
        else:
            raise PredictionOrderError(
                "ORDER_DETAIL_TOO_LARGE",
                "The order record exceeds the safe output size and cannot be returned.",
            )


# ---------------------------------------------------------------------------
# Action preconditions
# ---------------------------------------------------------------------------


def _safe_enum(value: Any, allowed: frozenset[str]) -> str:
    """Echo only a known enum value; anything else is reported as unrecognized."""
    return value if isinstance(value, str) and value in allowed else "unrecognized"


def _ensure_actionable(order: dict[str, Any], verb: str) -> None:
    """``verb`` is the past participle used in the message: ``replaced`` or ``canceled``."""
    state = order.get("state")
    pending = order.get("pendingAction")
    certainty = order.get("certainty")
    if state not in _ACTIONABLE_STATES:
        raise PredictionOrderError(
            "ORDER_NOT_ACTIONABLE",
            f"The order state {_safe_enum(state, ORDER_STATES)!r} cannot be {verb}.",
        )
    if certainty not in {None, "certain"}:
        raise PredictionOrderError(
            "ORDER_NOT_ACTIONABLE",
            f"The order state is uncertain ({_safe_enum(certainty, _CERTAINTY_VALUES)}); "
            f"reconcile the order before it is {verb}.",
        )
    if pending not in {None, "none"}:
        raise PredictionOrderError(
            "ORDER_NOT_ACTIONABLE",
            f"The order already has a pending {_safe_enum(pending, _PENDING_ACTIONS)} "
            "request; reconcile it first.",
        )


def _check_contract_constraints(contract: dict[str, Any], quantity: str, price: str) -> None:
    try:
        min_qty = contract.get("minTradeQty")
        if min_qty is not None and Decimal(quantity) < Decimal(str(min_qty)):
            raise PredictionOrderError("INVALID_ORDER", "quantity is below the contract minimum.")
        tick = contract.get("tickSize")
        if tick is not None and Decimal(str(tick)) > 0 and Decimal(price) % Decimal(str(tick)) != 0:
            raise PredictionOrderError(
                "INVALID_ORDER", "price does not align with the contract tick size."
            )
    except InvalidOperation:
        raise PredictionOrderError(
            "UPSTREAM_CONTRACT_ERROR", "Contract constraints are malformed."
        ) from None


# ---------------------------------------------------------------------------
# Transport helpers
# ---------------------------------------------------------------------------


async def _read(path: str, params: dict[str, Any]) -> httpx.Response:
    return await api_request("GET", path, params=params)


async def _mutate(
    method: str, path: str, *, placement: bool = False, **kwargs: Any
) -> httpx.Response:
    """Send one mutation, once. A transport failure after send is outcome-unknown."""
    try:
        return await api_request(method, path, **kwargs)
    except httpx.RequestError:
        raise PredictionOrderError(
            "REQUEST_OUTCOME_UNKNOWN",
            "The request may have reached the venue. " + _unknown_outcome_hint(placement),
        ) from None


async def _fresh_contract(symbol: str) -> dict[str, Any]:
    """Resolve the event through search, then read the current contract metadata."""
    search = _unwrap(
        await api_request(
            "GET",
            "/v1/predictions/search",
            params={"type": "contracts", "q": symbol, "perPage": 10},
        )
    )
    hits = search.get("hits") or []
    hit = (
        next((h for h in hits if isinstance(h, dict) and h.get("symbol") == symbol), None)
        if isinstance(hits, list)
        else None
    )
    if not isinstance(hit, dict) or not hit.get("eventId"):
        raise PredictionOrderError(
            "CONTRACT_NOT_FOUND", "No current prediction contract matches symbol."
        )
    event_id = str(hit["eventId"])
    current = _unwrap(
        await api_request("GET", f"/v1/predictions/events/{quote(event_id, safe='')}/contracts")
    )
    contracts = current.get("contracts") or []
    contract = (
        next((c for c in contracts if isinstance(c, dict) and c.get("symbol") == symbol), None)
        if isinstance(contracts, list)
        else None
    )
    if not isinstance(contract, dict):
        raise PredictionOrderError(
            "CONTRACT_NOT_FOUND", "The current event does not contain symbol."
        )
    if contract.get("state") != "ACTIVE" or contract.get("tradable") is not True:
        raise PredictionOrderError(
            "CONTRACT_NOT_TRADABLE", "The contract is not currently tradable."
        )
    return contract


async def _read_order(account_id: str, order_id: str) -> dict[str, Any]:
    response = await _read(
        f"/v1/predictions/orders/{quote(order_id, safe='')}", {"accountId": account_id}
    )
    order = _order_detail(_unwrap(response))["order"]
    _assert_order_identity(order, account_id, order_id)
    return order


# ---------------------------------------------------------------------------
# Formatters (viz-json; chartHints is None because order rows are not chartable)
# ---------------------------------------------------------------------------


def _ensure_size(result: dict[str, Any]) -> None:
    encoded = json.dumps(result, ensure_ascii=False, separators=(",", ":")).encode()
    if len(encoded) > _RESULT_MAX_BYTES:
        raise PredictionOrderError(
            "PREDICTION_RESULT_TOO_LARGE",
            "The prediction result exceeds the safe output size; request a smaller page.",
        )


def _result(
    data: Any, title: str, headers: list[str], rows: list[list[Any]], **extras: Any
) -> dict[str, Any]:
    if any(len(row) != len(headers) for row in rows):
        raise PredictionOrderError(
            "FORMATTER_CONTRACT_ERROR", "Prediction table columns do not match its rows."
        )
    result = {
        "schema_version": "1.0",
        "ok": True,
        "data": data,
        "table": {"type": "table", "title": title, "data": {"headers": headers, "rows": rows}},
        "chartHints": None,
        **extras,
    }
    _ensure_size(result)
    return result


def _contract_label(order: dict[str, Any]) -> Any:
    contract = order.get("contract")
    return contract.get("description") if isinstance(contract, dict) else None


def _order_row(order: dict[str, Any]) -> list[Any]:
    return [
        order.get("orderId"),
        order.get("symbol"),
        _contract_label(order),
        order.get("outcome"),
        order.get("side"),
        order.get("orderType"),
        order.get("quantity"),
        order.get("workingQuantity"),
        order.get("price"),
        order.get("workingPrice"),
        order.get("cumQty"),
        order.get("leavesQty"),
        order.get("avgPx"),
        order.get("timeInForce"),
        order.get("state"),
        order.get("pendingAction"),
        order.get("certainty"),
        order.get("updatedAt"),
    ]


def _order_summary(order: dict[str, Any]) -> dict[str, Any]:
    keys = (
        "orderId",
        "state",
        "certainty",
        "pendingAction",
        "quantity",
        "workingQuantity",
        "cumQty",
        "leavesQty",
        "avgPx",
    )
    return {key: order.get(key) for key in keys}


def _order_warnings(orders: list[dict[str, Any]]) -> list[str]:
    warnings: list[str] = []
    for order in orders:
        state = order.get("state")
        certainty = order.get("certainty")
        if state not in ORDER_STATES:
            warnings.append(f"Order {order.get('orderId')} has unknown state {state!r}.")
        if certainty not in _CERTAINTY_VALUES and certainty is not None:
            warnings.append(f"Order {order.get('orderId')} has unknown certainty {certainty!r}.")
        elif certainty not in {None, "certain"}:
            warnings.append(
                f"Order {order.get('orderId')} is uncertain ({certainty}); reconcile before acting."
            )
        if order.get("pendingAction") in _PENDING_ACTIONS:
            warnings.append(
                f"Order {order.get('orderId')} has a pending {order['pendingAction']} request; "
                "its working terms may still be active."
            )
    return list(dict.fromkeys(warnings))


def format_order_page(
    data: dict[str, Any], *, title: str, scope: Optional[str] = None
) -> dict[str, Any]:
    orders = data.get("orders") or []
    next_cursor = data.get("nextCursor")
    extras: dict[str, Any] = {
        "pagination": {
            "returned": len(orders),
            "nextCursor": next_cursor,
            "hasMore": bool(next_cursor),
        },
        "warnings": _order_warnings(orders),
    }
    if scope:
        extras["scope"] = scope
    return _result(data, title, ORDER_HEADERS, [_order_row(o) for o in orders], **extras)


def format_order_receipt(
    order: dict[str, Any], *, title: str, requested: Optional[dict[str, Any]] = None
) -> dict[str, Any]:
    warnings = _order_warnings([order])
    if (
        order.get("state") in {"pending_new", "new"}
        or order.get("pendingAction") in _PENDING_ACTIONS
    ):
        warnings.append(
            "Submitted; venue confirmation or execution is not implied by this receipt."
        )
    extras: dict[str, Any] = {
        "summary": _order_summary(order),
        "warnings": list(dict.fromkeys(warnings)),
    }
    if requested is not None:
        extras["requestedContext"] = requested
    return _result(order, title, ORDER_HEADERS, [_order_row(order)], **extras)


def format_order_detail(
    data: dict[str, Any],
    *,
    reports_total: int,
    events_total: int,
    next_cursor: Optional[str],
    reports_offset: int,
    events_offset: int,
) -> dict[str, Any]:
    order = data["order"]
    reports = data.get("reports") or []
    events = data.get("events") or []
    warnings = _order_warnings([order])
    if next_cursor:
        warnings.append("More reports or events are available; use detail_cursor to continue.")
    return _result(
        data,
        "Prediction Order Detail",
        ORDER_HEADERS,
        [_order_row(order)],
        summary=_order_summary(order),
        pagination={
            "reports": {"offset": reports_offset, "returned": len(reports), "total": reports_total},
            "events": {"offset": events_offset, "returned": len(events), "total": events_total},
            "nextCursor": next_cursor,
            "hasMore": next_cursor is not None,
        },
        warnings=warnings,
    )


def _mass_cancel_row(item: dict[str, Any]) -> list[Any]:
    scope = "entire account" if item.get("requestType") == "all" else "contract"
    return [
        item.get("massCancelId"),
        scope,
        item.get("symbol"),
        item.get("outcome"),
        item.get("status"),
        item.get("totalAffectedOrders"),
        item.get("requestedBy"),
        item.get("createdAt"),
        item.get("sentAt"),
        item.get("answeredAt"),
        item.get("rejectReason"),
    ]


def _mass_cancel_warnings(items: list[dict[str, Any]]) -> list[str]:
    warnings: list[str] = []
    for item in items:
        status = item.get("status")
        if status == "pending":
            warnings.append(
                "Mass-cancel submission is pending; individual orders are not yet "
                "confirmed canceled."
            )
        elif status not in _MASS_CANCEL_STATUSES:
            warnings.append(
                f"Mass cancel {item.get('massCancelId')} has unknown status {status!r}."
            )
    return list(dict.fromkeys(warnings))


def _mass_cancel_summary(item: dict[str, Any]) -> dict[str, Any]:
    keys = ("massCancelId", "status", "requestType", "symbol", "outcome", "totalAffectedOrders")
    return {key: item.get(key) for key in keys}


def format_mass_cancel(item: dict[str, Any], *, title: str) -> dict[str, Any]:
    return _result(
        item,
        title,
        MASS_CANCEL_HEADERS,
        [_mass_cancel_row(item)],
        summary=_mass_cancel_summary(item),
        warnings=_mass_cancel_warnings([item]),
    )


def format_mass_cancel_page(data: dict[str, Any]) -> dict[str, Any]:
    items = data.get("massCancels") or []
    next_cursor = data.get("nextCursor")
    return _result(
        data,
        "Prediction Mass Cancels",
        MASS_CANCEL_HEADERS,
        [_mass_cancel_row(item) for item in items],
        pagination={
            "returned": len(items),
            "nextCursor": next_cursor,
            "hasMore": bool(next_cursor),
        },
        warnings=_mass_cancel_warnings(items),
    )


# ---------------------------------------------------------------------------
# Implementations (called by the tool wrappers; each returns a viz-json dict)
# ---------------------------------------------------------------------------


async def list_prediction_orders_impl(
    account_id: str,
    status: Optional[str] = None,
    symbol: Optional[str] = None,
    placed_by: Optional[str] = None,
    limit: Optional[int] = None,
    cursor: Optional[str] = None,
) -> dict[str, Any]:
    account = _account_id(account_id)
    params = _query(
        accountId=account,
        status=_status_filter(status),
        symbol=_optional_text(symbol, "symbol"),
        placedBy=_optional_text(placed_by, "placed_by"),
        limit=_limit(limit),
        cursor=cursor,
    )
    data = _checked_order_page(_unwrap(await _read("/v1/predictions/orders", params)), account)
    return format_order_page(
        data,
        title="Current Prediction Orders",
        scope=(
            "Current trading day rolls over at 17:00 America/Chicago and includes "
            "older open orders."
        ),
    )


async def list_prediction_order_history_impl(
    account_id: str,
    status: Optional[str] = None,
    symbol: Optional[str] = None,
    placed_by: Optional[str] = None,
    limit: Optional[int] = None,
    cursor: Optional[str] = None,
    from_date: Optional[str] = None,
    to_date: Optional[str] = None,
) -> dict[str, Any]:
    account = _account_id(account_id)
    from_text = to_text = None
    start = end = None
    if from_date is not None:
        from_text = _timestamp_text(from_date, "from_date", "INVALID_FROM")
        start = _parse_timestamp(from_text)
    if to_date is not None:
        to_text = _timestamp_text(to_date, "to_date", "INVALID_TO")
        end = _parse_timestamp(to_text)
    if start is not None and end is not None and start >= end:
        raise PredictionOrderError("INVALID_TIME_RANGE", "from_date must be before to_date.")
    params = _query(
        accountId=account,
        status=_status_filter(status),
        symbol=_optional_text(symbol, "symbol"),
        placedBy=_optional_text(placed_by, "placed_by"),
        limit=_limit(limit),
        cursor=cursor,
        **{"from": from_text, "to": to_text},
    )
    data = _checked_order_page(
        _unwrap(await _read("/v1/predictions/orders/history", params)), account
    )
    return format_order_page(
        data,
        title="Prediction Order History",
        scope="Full account history; from_date is inclusive and to_date is exclusive.",
    )


async def get_prediction_order_impl(
    account_id: str,
    order_id: str,
    detail_limit: int = _DETAIL_PAGE_DEFAULT,
    detail_cursor: Optional[str] = None,
) -> dict[str, Any]:
    account = _account_id(account_id)
    order = _uuid(order_id, "order_id")
    limit = _detail_limit(detail_limit)
    response = await _read(
        f"/v1/predictions/orders/{quote(order, safe='')}", {"accountId": account}
    )
    full = _order_detail(_unwrap(response))
    _assert_order_identity(full["order"], account, order)
    reports, events = full["reports"], full["events"]
    fingerprint = _snapshot_fingerprint(full)
    reports_offset, events_offset = _parse_detail_cursor(detail_cursor, account, order, fingerprint)
    if reports_offset > len(reports) or events_offset > len(events):
        raise PredictionOrderError(
            "STALE_DETAIL_CURSOR",
            "detail_cursor is beyond this order snapshot; restart pagination.",
        )
    page_reports, page_events = _bounded_detail_page(
        full["order"], reports, events, reports_offset, events_offset, limit
    )
    next_reports = reports_offset + len(page_reports)
    next_events = events_offset + len(page_events)
    next_cursor = None
    if next_reports < len(reports) or next_events < len(events):
        next_cursor = _detail_cursor(account, order, fingerprint, next_reports, next_events)
    page = {"order": full["order"], "reports": page_reports, "events": page_events}
    return format_order_detail(
        page,
        reports_total=len(reports),
        events_total=len(events),
        next_cursor=next_cursor,
        reports_offset=reports_offset,
        events_offset=events_offset,
    )


async def get_prediction_mass_cancel_impl(account_id: str, mass_cancel_id: str) -> dict[str, Any]:
    account = _account_id(account_id)
    mass_cancel = _uuid(mass_cancel_id, "mass_cancel_id")
    response = await _read(
        f"/v1/predictions/orders/mass-cancels/{quote(mass_cancel, safe='')}", {"accountId": account}
    )
    item = _checked_mass_cancel(_unwrap(response), account)
    return format_mass_cancel(item, title="Prediction Mass Cancel")


async def list_prediction_mass_cancels_impl(
    account_id: str, limit: Optional[int] = None, cursor: Optional[str] = None
) -> dict[str, Any]:
    account = _account_id(account_id)
    params = _query(accountId=account, limit=_limit(limit), cursor=cursor)
    data = _checked_mass_cancel_page(
        _unwrap(await _read("/v1/predictions/orders/mass-cancels", params)), account
    )
    return format_mass_cancel_page(data)


async def place_prediction_order_impl(
    account_id: str,
    symbol: str,
    outcome: str,
    side: str,
    order_type: str,
    time_in_force: str,
    quantity: str,
    price: str,
    idempotency_key: str,
    stop_price: Optional[str] = None,
    expire_time: Optional[str] = None,
    client_order_ref: Optional[str] = None,
) -> dict[str, Any]:
    account = _account_id(account_id)
    key = _idempotency_key(idempotency_key)
    body = _place_body(
        account,
        symbol,
        outcome,
        side,
        order_type,
        time_in_force,
        quantity,
        price,
        stop_price,
        expire_time,
        client_order_ref,
    )
    contract = await _fresh_contract(body["symbol"])
    _check_contract_constraints(contract, body["quantity"], body["price"])
    response = await _mutate(
        "POST",
        "/v1/predictions/orders",
        placement=True,
        json=body,
        headers={"Idempotency-Key": key},
    )
    data = _unwrap(response, mutation=True, placement=True)
    _assert_account(_checked_order(data, mutation=True), account)
    requested = {**body, "idempotencyKey": key}
    return format_order_receipt(data, title="Prediction Order Submitted", requested=requested)


async def replace_prediction_order_impl(
    account_id: str,
    order_id: str,
    quantity: Optional[str] = None,
    price: Optional[str] = None,
    stop_price: Optional[str] = None,
    time_in_force: Optional[str] = None,
    expire_time: Optional[str] = None,
) -> dict[str, Any]:
    account = _account_id(account_id)
    order = _uuid(order_id, "order_id")
    changes: dict[str, str] = {}
    if quantity is not None:
        changes["quantity"] = _decimal_text(quantity, "quantity")
    if price is not None:
        changes["price"] = _decimal_text(price, "price")
    if stop_price is not None:
        changes["stopPx"] = _decimal_text(stop_price, "stop_price")
    if time_in_force is not None:
        changes["timeInForce"] = _choice(time_in_force, _TIME_IN_FORCE, "time_in_force")
    if expire_time is not None:
        changes["expireTime"] = _timestamp_text(expire_time, "expire_time")
    if not changes:
        raise PredictionOrderError("INVALID_ORDER", "At least one replacement term is required.")

    existing = await _read_order(account, order)
    _ensure_actionable(existing, "replaced")
    comparisons = {
        "quantity": "workingQuantity",
        "price": "workingPrice",
        "stopPx": "workingStopPx",
        "timeInForce": "timeInForce",
        "expireTime": "expireTime",
    }
    if all(existing.get(comparisons[key]) == value for key, value in changes.items()):
        raise PredictionOrderError("INVALID_ORDER", "Replacement terms do not change the order.")
    if "quantity" in changes and Decimal(changes["quantity"]) < Decimal(
        existing.get("cumQty") or "0"
    ):
        raise PredictionOrderError(
            "INVALID_ORDER", "quantity cannot be below the executed quantity."
        )
    effective_tif = changes.get("timeInForce", existing.get("timeInForce"))
    effective_expiry = changes.get("expireTime", existing.get("expireTime"))
    if effective_tif == "gtd" and not effective_expiry:
        raise PredictionOrderError("INVALID_ORDER", "A GTD order requires expire_time.")

    body = {"accountId": account, **changes}
    response = await _mutate("PATCH", f"/v1/predictions/orders/{quote(order, safe='')}", json=body)
    data = _unwrap(response, mutation=True)
    _assert_order_identity(_checked_order(data, mutation=True), account, order)
    return format_order_receipt(data, title="Prediction Order Replace Submitted", requested=body)


async def cancel_prediction_order_impl(account_id: str, order_id: str) -> dict[str, Any]:
    account = _account_id(account_id)
    order = _uuid(order_id, "order_id")
    existing = await _read_order(account, order)
    _ensure_actionable(existing, "canceled")
    body = {"accountId": account}
    response = await _mutate(
        "POST", f"/v1/predictions/orders/{quote(order, safe='')}/cancel", json=body
    )
    data = _unwrap(response, mutation=True)
    _assert_order_identity(_checked_order(data, mutation=True), account, order)
    return format_order_receipt(data, title="Prediction Order Cancel Submitted", requested=body)


async def mass_cancel_prediction_orders_impl(
    account_id: str,
    symbol: Optional[str] = None,
    outcome: Optional[str] = None,
) -> dict[str, Any]:
    account = _account_id(account_id)
    scope_symbol = None
    if symbol is not None:
        scope_symbol = _required_text(symbol, "symbol")
    scope_outcome = None
    if outcome is not None:
        scope_outcome = _choice(outcome, _OUTCOMES, "outcome", upper=True)
    if scope_outcome is not None and scope_symbol is None:
        raise PredictionOrderError("INVALID_ORDER", "symbol is required when outcome is supplied.")
    body: dict[str, Any] = {"accountId": account}
    if scope_symbol is not None:
        body["symbol"] = scope_symbol
    if scope_outcome is not None:
        body["outcome"] = scope_outcome
    response = await _mutate("POST", "/v1/predictions/orders/mass-cancels", json=body)
    item = _checked_mass_cancel(_unwrap(response, mutation=True), account, mutation=True)
    title = (
        "Prediction Account Mass Cancel Submitted"
        if scope_symbol is None
        else "Prediction Mass Cancel Submitted"
    )
    return format_mass_cancel(item, title=title)
