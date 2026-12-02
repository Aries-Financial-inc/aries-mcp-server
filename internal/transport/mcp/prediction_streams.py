"""Finite projections of the prediction API's SSE streams.

Each public function opens one or more bounded SSE connections, folds the
events into a current view and returns a viz-json payload (``table`` plus
``stream`` metadata). Snapshot mode returns once the snapshot is complete;
updates mode observes changes only for the requested finite window.

Input problems raise ``ValueError``; upstream or protocol problems raise
``PredictionStreamError``. The MCP ``safe_tool`` wrapper turns both into the
standard error shape.
"""

from __future__ import annotations

import asyncio
import codecs
import json
import time
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Any, AsyncIterable, Callable, Iterable, Optional

import httpx

from internal.transport.mcp.tools_common import get_client

_clock = time.monotonic

# Private snapshots can contain hundreds of complete order rows. One MiB is
# large enough for that documented shape while still bounding a single frame.
MAX_FRAME_BYTES = 1024 * 1024
MAX_TOTAL_BYTES = 4 * 1024 * 1024
MAX_EVENTS = 1000


class PredictionStreamError(RuntimeError):
    """A safe, locally generated stream failure (protocol, upstream or timeout)."""


@dataclass(frozen=True)
class SSEEvent:
    event: str
    data: str
    retry_ms: Optional[int] = None


@dataclass(frozen=True)
class SSEReadResult:
    events: tuple[SSEEvent, ...]
    stop_reason: str
    started_at_unix_ms: int
    ended_at_unix_ms: int
    bytes_read: int
    retry_ms: Optional[int]


class SSEParser:
    """Incremental UTF-8 SSE parser supporting CRLF and multiline data."""

    def __init__(self, *, max_frame_bytes: int = MAX_FRAME_BYTES) -> None:
        self._decoder = codecs.getincrementaldecoder("utf-8")(errors="strict")
        self._text = ""
        self._frame_lines: list[str] = []
        self._frame_bytes = 0
        self._max_frame_bytes = max_frame_bytes
        self.retry_ms: Optional[int] = None

    def feed(self, chunk: bytes, *, final: bool = False) -> list[SSEEvent]:
        try:
            self._text += self._decoder.decode(chunk, final=final)
        except UnicodeDecodeError as exc:
            raise PredictionStreamError("The prediction stream contained invalid UTF-8.") from exc
        events: list[SSEEvent] = []
        while True:
            newline = self._text.find("\n")
            if newline < 0:
                break
            line, self._text = self._text[:newline], self._text[newline + 1 :]
            if line.endswith("\r"):
                line = line[:-1]
            events.extend(self._accept_line(line))
        if self._frame_bytes + len(self._text.encode("utf-8")) > self._max_frame_bytes:
            raise PredictionStreamError("A prediction stream event exceeded the size limit.")
        if final:
            if self._text:
                line, self._text = self._text.rstrip("\r"), ""
                events.extend(self._accept_line(line))
            if self._frame_lines:
                events.extend(self._dispatch())
        return events

    def _accept_line(self, line: str) -> list[SSEEvent]:
        self._frame_bytes += len(line.encode("utf-8")) + 1
        if self._frame_bytes > self._max_frame_bytes:
            raise PredictionStreamError("A prediction stream event exceeded the size limit.")
        if line == "":
            return self._dispatch()
        self._frame_lines.append(line)
        return []

    def _dispatch(self) -> list[SSEEvent]:
        lines, self._frame_lines, self._frame_bytes = self._frame_lines, [], 0
        if not lines:
            return []
        event_name = "message"
        data: list[str] = []
        frame_retry: Optional[int] = None
        for line in lines:
            if line.startswith(":"):
                continue
            field_name, separator, value = line.partition(":")
            if separator and value.startswith(" "):
                value = value[1:]
            if field_name == "event":
                event_name = value or "message"
            elif field_name == "data":
                data.append(value)
            elif field_name == "retry" and value.isdecimal():
                frame_retry = int(value)
                self.retry_ms = frame_retry
        if not data:
            return []
        return [SSEEvent(event=event_name, data="\n".join(data), retry_ms=frame_retry)]


@dataclass
class _ReadState:
    """Mutable read state kept outside the task so partial events survive a deadline."""

    parser: SSEParser = field(default_factory=SSEParser)
    events: list[SSEEvent] = field(default_factory=list)
    total_bytes: int = 0
    stop_reason: str = "deadline"


async def _consume_chunks(
    chunks: AsyncIterable[bytes],
    state: _ReadState,
    *,
    max_events: int,
    stop_when: Optional[Callable[[tuple[SSEEvent, ...]], bool]],
) -> None:
    async for chunk in chunks:
        state.total_bytes += len(chunk)
        if state.total_bytes > MAX_TOTAL_BYTES:
            raise PredictionStreamError("The prediction stream exceeded the total byte limit.")
        state.events.extend(state.parser.feed(chunk))
        if stop_when is not None and stop_when(tuple(state.events)):
            state.stop_reason = "complete"
            return
        if len(state.events) >= max_events:
            del state.events[max_events:]
            state.stop_reason = "max_events"
            return
    state.events.extend(state.parser.feed(b"", final=True))
    if stop_when is not None and stop_when(tuple(state.events)):
        state.stop_reason = "complete"
    elif len(state.events) > max_events:
        del state.events[max_events:]
        state.stop_reason = "max_events"
    else:
        state.stop_reason = "eof"


async def read_sse_chunks(
    chunks: AsyncIterable[bytes],
    *,
    max_events: int = 100,
    stop_when: Optional[Callable[[tuple[SSEEvent, ...]], bool]] = None,
) -> tuple[tuple[SSEEvent, ...], str, int, Optional[int]]:
    """Parse an async byte stream without any network I/O.

    Returns ``(events, stop_reason, bytes_read, retry_ms)``. Used by
    :func:`read_prediction_sse` and directly by tests.
    """
    state = _ReadState()
    await _consume_chunks(chunks, state, max_events=max_events, stop_when=stop_when)
    return tuple(state.events), state.stop_reason, state.total_bytes, state.parser.retry_ms


async def read_prediction_sse(
    path: str,
    *,
    params: dict[str, str],
    wait_seconds: float = 5.0,
    max_events: int = 100,
    stop_when: Optional[Callable[[tuple[SSEEvent, ...]], bool]] = None,
) -> SSEReadResult:
    """Read one SSE connection within strict byte, event and wall-clock bounds.

    Credentials, account and session headers come from ``get_client()``.
    """
    if not 0 < wait_seconds <= 20:
        raise ValueError("wait_seconds must be greater than 0 and at most 20")
    if not 1 <= max_events <= MAX_EVENTS:
        raise ValueError(f"max_events must be between 1 and {MAX_EVENTS}")

    started_ms = int(time.time() * 1000)
    deadline = _clock() + wait_seconds
    state = _ReadState()
    opened = False

    async def _run() -> None:
        nonlocal opened
        client = await get_client()
        timeout = httpx.Timeout(wait_seconds, connect=min(wait_seconds, 10.0))
        async with client.stream(
            "GET",
            path,
            params=params,
            headers={"Accept": "text/event-stream"},
            timeout=timeout,
        ) as response:
            opened = True
            response.raise_for_status()
            content_type = response.headers.get("content-type", "").lower()
            if "text/event-stream" not in content_type:
                raise PredictionStreamError(
                    "The prediction stream returned an unexpected content type."
                )
            await _consume_chunks(
                response.aiter_bytes(), state, max_events=max_events, stop_when=stop_when
            )

    remaining = max(0.0, deadline - _clock())
    try:
        await asyncio.wait_for(_run(), timeout=remaining)
    except (asyncio.TimeoutError, httpx.ReadTimeout):
        state.stop_reason = "deadline"
    except httpx.RequestError as exc:
        if not opened:
            raise PredictionStreamError("The prediction stream could not be opened.") from exc
        # Complete frames already parsed are kept; the caller reconnects from a fresh snapshot.
        state.stop_reason = "disconnect"

    return SSEReadResult(
        events=tuple(state.events),
        stop_reason=state.stop_reason,
        started_at_unix_ms=started_ms,
        ended_at_unix_ms=int(time.time() * 1000),
        bytes_read=state.total_bytes,
        retry_ms=state.parser.retry_ms,
    )


# ---------------------------------------------------------------------------
# Input and payload helpers
# ---------------------------------------------------------------------------


def _csv_values(value: Optional[str], name: str) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, str):
        raise ValueError(f"{name} must be a CSV string.")
    result: list[str] = []
    seen: set[str] = set()
    for raw in value.split(","):
        item = raw.strip()
        if not item:
            continue
        if item not in seen:
            seen.add(item)
            result.append(item)
    return result


def _controls(mode: str, wait_seconds: float, max_events: int) -> tuple[str, float, int]:
    if mode not in {"snapshot", "updates"}:
        raise ValueError("mode must be snapshot or updates.")
    if isinstance(wait_seconds, bool) or not isinstance(wait_seconds, (int, float)):
        raise ValueError("wait_seconds must be numeric.")
    if not 0 < float(wait_seconds) <= 20:
        raise ValueError("wait_seconds must be greater than 0 and at most 20.")
    if (
        isinstance(max_events, bool)
        or not isinstance(max_events, int)
        or not 1 <= max_events <= 1000
    ):
        raise ValueError("max_events must be an integer from 1 to 1000.")
    return mode, float(wait_seconds), max_events


def _account(account_id: Any) -> str:
    if not isinstance(account_id, str) or not account_id.strip():
        raise ValueError("account_id is required and must be a non-empty string.")
    return account_id.strip()


def _payload(event: SSEEvent) -> dict[str, Any]:
    try:
        value = json.loads(event.data)
    except (ValueError, UnicodeError) as exc:
        raise PredictionStreamError("The prediction stream sent malformed JSON.") from exc
    if not isinstance(value, dict):
        raise PredictionStreamError("The prediction stream event was not an object.")
    return value


def _version(value: Any) -> Optional[int]:
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None


def _object(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _finite_decimal(value: Any, field_label: str) -> Decimal:
    try:
        parsed = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        parsed = Decimal("NaN")
    if not parsed.is_finite():
        raise PredictionStreamError(
            f"The position stream returned an invalid or non-finite {field_label}."
        )
    return parsed


def _decimal_is_zero(value: Any) -> bool:
    return _finite_decimal(value, "quantity") == 0


def _validate_position_numbers(position: dict[str, Any]) -> None:
    quantity = _finite_decimal(position.get("qty"), "quantity")
    for field_name, label in (
        ("cost", "cost"),
        ("avgPx", "average price"),
        ("realizedPnl", "realized P&L"),
    ):
        if position.get(field_name) is not None:
            _finite_decimal(position[field_name], label)
    if quantity != 0 and position.get("outcome") not in {"YES", "NO"}:
        raise PredictionStreamError("An open position must identify a YES or NO outcome.")
    contract = _object(position.get("contract"))
    if contract.get("settlementValue") is not None:
        settlement = _finite_decimal(contract["settlementValue"], "settlement value")
        if settlement < 0 or settlement > 1:
            raise PredictionStreamError(
                "The position stream returned a settlement value outside 0 to 1."
            )


def _stream_meta(
    result: SSEReadResult, *, complete: bool, missing: Iterable[str] = (), **extra: Any
) -> dict[str, Any]:
    return {
        "mode": extra.pop("mode"),
        "snapshotComplete": complete,
        "startedAtUnixMs": result.started_at_unix_ms,
        "endedAtUnixMs": result.ended_at_unix_ms,
        "observationWindowMs": result.ended_at_unix_ms - result.started_at_unix_ms,
        "stopReason": result.stop_reason,
        "eventCount": len(result.events),
        "bytesRead": result.bytes_read,
        "missingSymbols": list(missing),
        "continuousAfterClose": False,
        **extra,
    }


def _stream_result(
    data: dict[str, Any],
    title: str,
    headers: list[str],
    rows: list[list[Any]],
    *,
    stream: dict[str, Any],
    warnings: list[str],
) -> dict[str, Any]:
    """Viz-json success envelope: ``table`` feeds format_output; root fields carry the rest."""
    if any(len(row) != len(headers) for row in rows):
        raise PredictionStreamError("Prediction table columns do not match its rows.")
    return {
        "schema_version": "1.0",
        "ok": True,
        "data": data,
        "table": {"type": "table", "title": title, "data": {"headers": headers, "rows": rows}},
        "chartHints": None,
        "stream": stream,
        "warnings": warnings,
    }


# ---------------------------------------------------------------------------
# Live prices (public: no account)
# ---------------------------------------------------------------------------


async def get_prediction_live_prices_impl(
    symbols: Optional[str] = None,
    events: Optional[str] = None,
    mode: str = "snapshot",
    wait_seconds: float = 5,
    max_events: int = 100,
) -> dict[str, Any]:
    mode, wait_seconds, max_events = _controls(mode, wait_seconds, max_events)
    symbol_list, event_list = _csv_values(symbols, "symbols"), _csv_values(events, "events")
    if not symbol_list and not event_list:
        raise ValueError("At least one symbol or event is required.")
    if len(symbol_list) > 200:
        raise ValueError("At most 200 symbols may be requested.")
    subscribed: list[str] = []

    def complete(seen: tuple[SSEEvent, ...]) -> bool:
        nonlocal subscribed
        snapshots: set[str] = set()
        for event in seen:
            body = _payload(event)
            if event.event == "subscribed":
                raw = body.get("symbols")
                if isinstance(raw, list) and all(isinstance(item, str) for item in raw):
                    subscribed = list(dict.fromkeys(raw))
            elif event.event == "snapshot" and isinstance(body.get("symbol"), str):
                snapshots.add(body["symbol"])
        return (
            mode == "snapshot"
            and bool(subscribed or not symbol_list)
            and set(subscribed) <= snapshots
        )

    params: dict[str, str] = {}
    if symbol_list:
        params["symbols"] = ",".join(symbol_list)
    if event_list:
        params["events"] = ",".join(event_list)
    deadline = _clock() + wait_seconds
    # Up to three bounded connections may each need subscribed + 200 snapshots
    # before caller-budgeted updates. This remains under the hard transport cap.
    read_budget = min(1000, max_events + (201 * 3))
    results: list[SSEReadResult] = []
    all_events: list[SSEEvent] = []
    for connection in range(3):
        remaining = deadline - _clock()
        if remaining <= 0 or len(all_events) >= read_budget:
            break
        item = await read_prediction_sse(
            "/v1/predictions/stream",
            params=params,
            wait_seconds=remaining,
            # A valid subscription can require subscribed + 200 mandatory snapshots.
            # max_events bounds observations after initialization, not completeness.
            max_events=read_budget - len(all_events),
            stop_when=complete if mode == "snapshot" else None,
        )
        results.append(item)
        all_events.extend(item.events)
        if item.stop_reason in {"complete", "deadline", "max_events"}:
            break
        if connection < 2:
            retry_seconds = min((item.retry_ms or 0) / 1000, max(0.0, deadline - _clock()))
            if retry_seconds:
                await asyncio.sleep(retry_seconds)
    if not results:
        raise PredictionStreamError("The live-price snapshot did not start before the deadline.")
    first, last = results[0], results[-1]
    result = SSEReadResult(
        events=tuple(all_events),
        stop_reason=last.stop_reason,
        started_at_unix_ms=first.started_at_unix_ms,
        ended_at_unix_ms=last.ended_at_unix_ms,
        bytes_read=sum(item.bytes_read for item in results),
        retry_ms=last.retry_ms,
    )

    records: dict[str, dict[str, Any]] = {}
    observations: list[dict[str, Any]] = []
    gaps: set[str] = set()
    snapshots_after_gap: set[str] = set()
    trade_ids: set[str] = set()
    requested_event_map: dict[str, list[str]] = {}
    unknown_events: list[str] = []
    for event in result.events:
        body = _payload(event)
        if event.event == "subscribed":
            raw_symbols = body.get("symbols")
            if not isinstance(raw_symbols, list) or not all(
                isinstance(x, str) for x in raw_symbols
            ):
                raise PredictionStreamError("Invalid subscribed event.")
            subscribed = list(dict.fromkeys(raw_symbols))
            # Reconnects have no resume token. A new subscribed/snapshot cycle
            # replaces the working view instead of merging stale state.
            records.clear()
            gaps.clear()
            snapshots_after_gap.clear()
            if len(subscribed) > 200:
                raise ValueError("The expanded stream exceeded 200 contracts.")
            raw_map = body.get("events")
            if isinstance(raw_map, dict):
                requested_event_map = {
                    str(key): [str(v) for v in value]
                    for key, value in raw_map.items()
                    if isinstance(value, list)
                }
            continue
        symbol = body.get("symbol")
        if not isinstance(symbol, str):
            if event.event not in {"message"}:
                unknown_events.append(event.event)
            continue
        if event.event == "snapshot":
            if not all(
                isinstance(body.get(field_name), dict) for field_name in ("yes", "no", "contract")
            ):
                raise PredictionStreamError(
                    "The live-price snapshot is missing required price or contract fields."
                )
            records[symbol] = {
                "symbol": symbol,
                "eventId": body.get("eventId"),
                "yes": body.get("yes"),
                "no": body.get("no"),
                "contract": body.get("contract"),
                "receivedAtUnixMs": body.get("receivedAtUnixMs"),
                "snapshotNoPriceProvenance": "derived_from_yes_when_venue_outcome_untagged",
            }
            if symbol in gaps:
                snapshots_after_gap.add(symbol)
        elif event.event == "trade":
            outcome = body.get("outcome")
            if symbol in records and outcome in {"YES", "NO"}:
                records[symbol][outcome.lower()] = {
                    "last": body.get("price"),
                    "lastSize": body.get("size"),
                    "provenance": "tagged_trade",
                }
                records[symbol]["receivedAtUnixMs"] = body.get("receivedAtUnixMs")
            if isinstance(body.get("tradeId"), str):
                trade_ids.add(body["tradeId"])
            if len(observations) < max_events:
                observations.append({"type": "trade", **body})
        elif event.event == "stats":
            if symbol in records:
                records[symbol]["contract"] = body.get("contract")
            if len(observations) < max_events:
                observations.append({"type": "stats", **body})
        elif event.event == "bid":
            if len(observations) < max_events:
                observations.append({"type": "bid", **body})
        elif event.event == "gap":
            gaps.add(symbol)
            snapshots_after_gap.discard(symbol)
            if len(observations) < max_events:
                observations.append({"type": "gap", **body})
        else:
            unknown_events.append(event.event)

    missing = [symbol for symbol in subscribed if symbol not in records]
    unresolved_gaps = sorted(gaps - snapshots_after_gap)
    complete_snapshot = bool(subscribed or (not symbol_list and event_list)) and not missing
    if not complete_snapshot:
        raise PredictionStreamError(
            "The live-price snapshot did not complete in time. "
            f"Missing symbols: {', '.join(missing[:20]) or 'none reported'}; "
            f"stop reason: {result.stop_reason}."
        )
    rows: list[list[Any]] = []
    for symbol in subscribed:
        row = records[symbol]
        yes, no, contract = row.get("yes") or {}, row.get("no") or {}, row.get("contract") or {}
        rows.append(
            [
                symbol,
                row.get("eventId"),
                yes.get("last"),
                no.get("last"),
                yes.get("lastSize"),
                no.get("lastSize"),
                contract.get("volume"),
                contract.get("openInterest"),
                contract.get("tradingSession"),
                row.get("receivedAtUnixMs"),
            ]
        )
    warnings: list[str] = []
    if unresolved_gaps:
        warnings.append("Updates have unresolved gaps; affected symbols require a fresh snapshot.")
    if result.stop_reason in {"deadline", "max_events"} and mode == "updates":
        warnings.append("The bounded observation window may omit later or intermediate updates.")
    if unknown_events:
        warnings.append("Unknown stream event types were ignored and reported in stream metadata.")
    return _stream_result(
        {"prices": [records[s] for s in subscribed], "observations": observations},
        "Prediction Live Prices",
        [
            "Symbol",
            "Event ID",
            "YES Last",
            "NO Last",
            "YES Last Size",
            "NO Last Size",
            "Volume",
            "Open Interest",
            "Session",
            "Received At",
        ],
        rows,
        stream=_stream_meta(
            result,
            complete=not unresolved_gaps,
            mode=mode,
            subscribedSymbols=subscribed,
            subscribedCount=len(subscribed),
            receivedCount=len(records),
            expandedEvents=requested_event_map,
            gaps=sorted(gaps),
            unresolvedGaps=unresolved_gaps,
            matchCount=len(trade_ids),
            unknownEventTypes=sorted(set(unknown_events)),
            connectionCount=len(results),
            observationCoverageComplete=len(results) == 1 and not gaps,
            coverageGap=len(results) > 1 or bool(gaps),
        ),
        warnings=warnings,
    )


# ---------------------------------------------------------------------------
# Account-scoped streams (orders, positions): account_id is an explicit argument
# ---------------------------------------------------------------------------


async def _read_private_stream(
    *, account_id: str, kind: str, mode: str, wait_seconds: float, max_events: int
) -> tuple[SSEReadResult, list[tuple[str, dict[str, Any]]]]:
    mode, wait_seconds, max_events = _controls(mode, wait_seconds, max_events)

    def complete(seen: tuple[SSEEvent, ...]) -> bool:
        return mode == "snapshot" and any(event.event == "snapshot" for event in seen)

    deadline = _clock() + wait_seconds
    results: list[SSEReadResult] = []
    all_events: list[SSEEvent] = []
    have_snapshot = False
    latest_snapshot_complete = False
    unresolved_resync = False
    for connection in range(3):
        remaining = deadline - _clock()
        if remaining <= 0 or len(all_events) >= max_events:
            break
        result = await read_prediction_sse(
            f"/v1/predictions/{kind}/stream",
            params={"accountId": account_id},
            wait_seconds=remaining,
            max_events=max_events - len(all_events),
            stop_when=(
                complete
                if mode == "snapshot"
                else lambda seen: any(event.event == "resync" for event in seen)
            ),
        )
        results.append(result)
        segment = [(event.event, _payload(event)) for event in result.events]
        snapshot_indexes = [i for i, (name, _) in enumerate(segment) if name == "snapshot"]
        latest_snapshot_complete = bool(snapshot_indexes)
        if snapshot_indexes:
            first_snapshot = snapshot_indexes[0]
            if any(name in {"order", "position"} for name, _ in segment[:first_snapshot]):
                raise PredictionStreamError(
                    f"The {kind} stream sent an update before its snapshot."
                )
            have_snapshot = True
            unresolved_resync = False
            all_events.extend(result.events)
            if any(name == "resync" for name, _ in segment):
                unresolved_resync = True
        if mode == "snapshot":
            break
        should_reconnect = unresolved_resync or result.stop_reason in {"eof", "disconnect"}
        if not should_reconnect:
            break
        # No event IDs exist. A reconnect starts from a new snapshot and the
        # processors below replace their working set when they encounter it.
        if connection < 2:
            retry_seconds = min((result.retry_ms or 0) / 1000, max(0.0, deadline - _clock()))
            if retry_seconds:
                await asyncio.sleep(retry_seconds)
    if not results:
        raise PredictionStreamError(f"The {kind} snapshot did not start before the deadline.")
    first, last = results[0], results[-1]
    result = SSEReadResult(
        events=tuple(all_events),
        stop_reason=last.stop_reason,
        started_at_unix_ms=first.started_at_unix_ms,
        ended_at_unix_ms=last.ended_at_unix_ms,
        bytes_read=sum(item.bytes_read for item in results),
        retry_ms=last.retry_ms,
    )
    decoded = [(event.event, _payload(event)) for event in all_events]
    if not have_snapshot or not latest_snapshot_complete or unresolved_resync:
        raise PredictionStreamError(
            f"The {kind} snapshot did not complete in time (stop reason: {result.stop_reason})."
        )
    return result, decoded


async def get_prediction_order_updates_impl(
    account_id: str,
    mode: str = "snapshot",
    wait_seconds: float = 5,
    max_events: int = 100,
) -> dict[str, Any]:
    account_id = _account(account_id)
    result, events = await _read_private_stream(
        account_id=account_id,
        kind="orders",
        mode=mode,
        wait_seconds=wait_seconds,
        max_events=max_events,
    )
    orders: dict[str, dict[str, Any]] = {}
    observed: list[dict[str, Any]] = []
    resync_reasons: list[str] = []
    snapshot_count = 0
    for name, body in events:
        if name == "snapshot":
            if body.get("accountId") != account_id or not isinstance(body.get("orders"), list):
                raise PredictionStreamError("Invalid order snapshot.")
            candidate: dict[str, dict[str, Any]] = {}
            for order in body["orders"]:
                if (
                    not isinstance(order, dict)
                    or not isinstance(order.get("orderId"), str)
                    or _version(order.get("version")) is None
                ):
                    raise PredictionStreamError("The order snapshot contains an invalid row.")
                if order.get("accountId") != account_id:
                    raise PredictionStreamError("The order stream returned a different account.")
                candidate[order["orderId"]] = order
            orders = candidate
            observed = []
            snapshot_count += 1
        elif name == "order":
            if body.get("accountId") != account_id:
                raise PredictionStreamError("The order stream returned a different account.")
            order_id, version = body.get("orderId"), _version(body.get("version"))
            if isinstance(order_id, str) and version is not None:
                held_version = _version(orders.get(order_id, {}).get("version"))
                if held_version is None or version > held_version:
                    orders[order_id] = body
                    observed.append(body)
        elif name == "resync":
            resync_reasons.append(str(body.get("reason") or "unknown"))
    rows: list[list[Any]] = []
    for order in orders.values():
        contract = _object(order.get("contract"))
        rows.append(
            [
                order.get("orderId"),
                order.get("symbol"),
                contract.get("description"),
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
        )
    warnings = ["Use prediction order history for orders closed before the current trading day."]
    if resync_reasons:
        warnings.append(
            "The stream requested resynchronization and recovered with a fresh snapshot; "
            "updates before recovery do not provide continuous coverage."
        )
    return _stream_result(
        {"accountId": account_id, "orders": list(orders.values()), "updates": observed},
        "Prediction Order Updates",
        [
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
        ],
        rows,
        stream=_stream_meta(
            result,
            complete=True,
            mode=mode,
            snapshotCount=snapshot_count,
            resync=bool(resync_reasons),
            resyncReasons=resync_reasons,
            observationCoverageComplete=snapshot_count == 1 and not resync_reasons,
            coverageGap=snapshot_count > 1 or bool(resync_reasons),
        ),
        warnings=warnings,
    )


async def get_prediction_positions_impl(
    account_id: str,
    mode: str = "snapshot",
    wait_seconds: float = 5,
    max_events: int = 100,
    include_valuation: bool = False,
) -> dict[str, Any]:
    account_id = _account(account_id)
    mode, wait_seconds, max_events = _controls(mode, wait_seconds, max_events)
    valuation_deadline = _clock() + wait_seconds
    result, events = await _read_private_stream(
        account_id=account_id,
        kind="positions",
        mode=mode,
        wait_seconds=wait_seconds,
        max_events=max_events,
    )
    positions: dict[str, dict[str, Any]] = {}
    versions: dict[str, int] = {}
    tombstones: dict[str, int] = {}
    observed: list[dict[str, Any]] = []
    resync_reasons: list[str] = []
    snapshot_count = 0
    for name, body in events:
        if name == "snapshot":
            if body.get("accountId") != account_id or not isinstance(body.get("positions"), list):
                raise PredictionStreamError("Invalid position snapshot.")
            positions, versions, tombstones = {}, {}, {}
            observed = []
            for position in body["positions"]:
                if not isinstance(position, dict) or not isinstance(position.get("symbol"), str):
                    raise PredictionStreamError("The position snapshot contains an invalid row.")
                version = _version(position.get("version"))
                if version is None:
                    raise PredictionStreamError(
                        "The position snapshot contains an invalid version."
                    )
                if position.get("accountId") != account_id:
                    raise PredictionStreamError("The position stream returned a different account.")
                _validate_position_numbers(position)
                versions[position["symbol"]] = version
                if not _decimal_is_zero(position.get("qty")):
                    positions[position["symbol"]] = position
            snapshot_count += 1
        elif name == "position":
            if body.get("accountId") != account_id:
                raise PredictionStreamError("The position stream returned a different account.")
            symbol, version = body.get("symbol"), _version(body.get("version"))
            if (
                not isinstance(symbol, str)
                or version is None
                or version <= versions.get(symbol, -1)
            ):
                continue
            _validate_position_numbers(body)
            versions[symbol] = version
            observed.append(body)
            if _decimal_is_zero(body.get("qty")):
                positions.pop(symbol, None)
                tombstones[symbol] = version
            else:
                positions[symbol] = body
                tombstones.pop(symbol, None)
        elif name == "resync":
            resync_reasons.append(str(body.get("reason") or "unknown"))

    warnings: list[str] = []
    valuation_missing: list[str] = []
    if include_valuation and positions:
        unsettled: list[str] = []
        for symbol, position in positions.items():
            contract = _object(position.get("contract"))
            if contract.get("state") != "SETTLED":
                unsettled.append(symbol)
                continue
            if contract.get("settlementValue") is None:
                position["valuation"] = {
                    "markPrice": None,
                    "markSource": None,
                    "markTime": contract.get("settledAt"),
                    "unrealizedPnl": None,
                }
                valuation_missing.append(symbol)
                continue
            settlement = _finite_decimal(contract["settlementValue"], "settlement value")
            settled_mark = (
                settlement if position.get("outcome") == "YES" else Decimal("1") - settlement
            )
            avg_price = _finite_decimal(position.get("avgPx"), "average price")
            quantity = _finite_decimal(position.get("qty"), "quantity")
            position["valuation"] = {
                "markPrice": str(settled_mark),
                "markSource": "settlement",
                "markTime": contract.get("settledAt"),
                "unrealizedPnl": str((settled_mark - avg_price) * quantity),
            }
        try:
            marks: dict[str, dict[str, Any]] = {}
            if unsettled:
                remaining = valuation_deadline - _clock()
                if remaining <= 0:
                    raise TimeoutError("The shared stream deadline was exhausted.")
                prices = await get_prediction_live_prices_impl(
                    symbols=",".join(unsettled),
                    mode="snapshot",
                    wait_seconds=remaining,
                    max_events=max(max_events, len(unsettled) + 1),
                )
                marks = {item["symbol"]: item for item in prices["data"]["prices"]}
            for symbol in unsettled:
                position = positions[symbol]
                mark: Any = None
                source: Optional[str] = None
                mark_time: Any = None
                market = marks.get(symbol, {})
                price = market.get(str(position.get("outcome", "")).lower())
                if isinstance(price, dict):
                    mark = price.get("last")
                    source = "live_price" if mark is not None else None
                    mark_time = market.get("receivedAtUnixMs") if mark is not None else None
                position["valuation"] = {
                    "markPrice": str(mark) if mark is not None else None,
                    "markSource": source,
                    "markTime": mark_time,
                    "unrealizedPnl": None,
                }
                if mark is not None:
                    mark_decimal = _finite_decimal(mark, "live mark")
                    avg_price = _finite_decimal(position.get("avgPx"), "average price")
                    quantity = _finite_decimal(position.get("qty"), "quantity")
                    position["valuation"]["unrealizedPnl"] = str(
                        (mark_decimal - avg_price) * quantity
                    )
                else:
                    valuation_missing.append(symbol)
        except Exception:
            warnings.append(
                "Live valuation was unavailable; booked position values are still complete."
            )
            valuation_missing.extend(
                symbol for symbol in unsettled if symbol not in valuation_missing
            )
    if resync_reasons:
        warnings.append(
            "The stream requested resynchronization and recovered with a fresh snapshot; "
            "updates before recovery do not provide continuous coverage."
        )
    rows: list[list[Any]] = []
    for position in positions.values():
        contract = _object(position.get("contract"))
        rows.append(
            [
                position.get("symbol"),
                contract.get("description"),
                position.get("outcome"),
                position.get("qty"),
                position.get("cost"),
                position.get("avgPx"),
                position.get("realizedPnl"),
                contract.get("state"),
                position.get("updatedAt"),
            ]
        )
    return _stream_result(
        {"accountId": account_id, "positions": list(positions.values()), "updates": observed},
        "Prediction Positions",
        [
            "Symbol",
            "Contract",
            "Outcome",
            "Quantity",
            "Cost",
            "Average Price",
            "Realized P&L",
            "Contract State",
            "Updated At",
        ],
        rows,
        stream=_stream_meta(
            result,
            complete=True,
            mode=mode,
            snapshotCount=snapshot_count,
            resync=bool(resync_reasons),
            resyncReasons=resync_reasons,
            observationCoverageComplete=snapshot_count == 1 and not resync_reasons,
            coverageGap=snapshot_count > 1 or bool(resync_reasons),
            valuationRequested=include_valuation,
            valuationComplete=(not valuation_missing) if include_valuation else None,
            valuationMissingSymbols=valuation_missing,
            tombstones=[{"symbol": key, "version": value} for key, value in tombstones.items()],
        ),
        warnings=warnings,
    )
