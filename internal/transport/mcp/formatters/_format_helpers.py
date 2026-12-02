"""Display-formatting helpers shared by viz-json formatters.

These helpers ensure date/year/quarter cells start with non-numeric content so
the chatbot frontend's numeric auto-formatter doesn't render values like
``2025`` as ``2,025`` or ``2026-02-10`` as ``$2,026.00``.
"""

import json
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Any, Optional
from zoneinfo import ZoneInfo

_ZWSP = "\u200b"

US_EASTERN = ZoneInfo("America/New_York")


def _fmt_datetime_et(value: Any) -> str:
    """Render a UTC timestamp / datetime converted to US Eastern with 'ET' suffix.

    For fields that always carry a time-of-day (trade/quote timestamps,
    'last updated' fields). Accepts unix seconds (auto-detects millis) or
    ISO strings; naive datetimes are assumed UTC. Output:
    'Feb 10, 2026 14:30:00 ET'. Returns '' for None/empty; falls back to
    str(value) on parse failure.
    """
    if value is None or value == "":
        return ""

    if isinstance(value, (int, float)):
        ts = float(value)
        if ts > 1e12:
            ts /= 1000.0
        try:
            dt = datetime.fromtimestamp(ts, tz=timezone.utc)
        except (ValueError, OSError, OverflowError):
            return str(value)
    else:
        s = str(value).strip()
        try:
            dt = datetime.fromisoformat(s.replace("Z", "+00:00").replace(" ", "T"))
        except (ValueError, TypeError):
            return s
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)

    return dt.astimezone(US_EASTERN).strftime("%b %d, %Y %H:%M:%S ET")


def _fmt_year(value: Any) -> str:
    """Render a year so the frontend won't auto-format it as a number.

    Appends a zero-width space; visually identical to the bare year.
    Returns '' for None/empty.
    """
    if value is None or value == "":
        return ""
    return f"{value}{_ZWSP}"


def _fmt_date(value: Any, *, with_time: bool = False) -> str:
    """Render a date / datetime with a non-numeric leading token.

    Accepts:
      - 'YYYY-MM-DD'                -> 'Feb 10, 2026'
      - 'YYYY-MM-DD HH:MM:SS' or    -> 'Feb 10, 2026 14:30:00'
        ISO datetime
      - unix timestamp in seconds   -> 'Feb 10, 2026' (or with time if non-midnight)
      - unix timestamp in millis    -> auto-detected (>1e12) and converted
      - numeric string ``"1737..."`` -> coerced and routed through the timestamp path

    Implausible epoch results (year < 1970 or > 2100) are rejected and the
    raw string is replaced with ``"-"`` so the chatbot frontend can never
    parse it as a number.

    ``with_time`` is a hint, not a force: we only emit time when the source
    actually carries one. Returns '' for None/empty.
    """
    if value is None or value == "":
        return ""

    if isinstance(value, str):
        s_strip = value.strip()
        if s_strip and not s_strip.startswith("-") and s_strip.replace(".", "", 1).isdigit():
            try:
                value = float(s_strip)
            except ValueError:
                pass

    dt = None
    source_has_time = False

    if isinstance(value, (int, float)):
        ts = float(value)
        if ts > 1e12:
            ts /= 1000.0
        try:
            dt = datetime.fromtimestamp(ts, tz=timezone.utc)
        except (ValueError, OSError, OverflowError):
            return "-"
        if not 1970 <= dt.year <= 2100:
            return "-"
        source_has_time = dt.hour != 0 or dt.minute != 0 or dt.second != 0
    else:
        s = str(value).strip()
        iso_candidate = s.replace("Z", "+00:00").replace(" ", "T")
        try:
            dt = datetime.fromisoformat(iso_candidate)
            source_has_time = "T" in iso_candidate[10:11] and (dt.hour != 0 or dt.minute != 0 or dt.second != 0)
        except (ValueError, TypeError):
            try:
                dt = datetime.strptime(s[:10], "%Y-%m-%d")
            except ValueError:
                return s

    if with_time and source_has_time:
        return dt.strftime("%b %d, %Y %H:%M:%S")
    return dt.strftime("%b %d, %Y")


def _fmt_quarter(value: Any) -> str:
    """Render a quarter as 'Qn' (e.g. 1 -> 'Q1'). '' for None/empty."""
    if value is None or value == "":
        return ""
    s = str(value).strip()
    if s.upper().startswith("Q"):
        return s.upper()
    return f"Q{s}"


def _fmt_dollar(value: Any) -> str:
    """Format a numeric value as $X,XXX.XX. Returns '' if value is None/invalid."""
    if value is None or value == "":
        return ""
    try:
        return f"${float(value):,.2f}"
    except (ValueError, TypeError):
        return ""


def _fmt_pct(value: Any) -> str:
    """Format a numeric value as X.XX%. Returns '' if value is None/invalid."""
    if value is None or value == "":
        return ""
    try:
        return f"{float(value):.2f}%"
    except (ValueError, TypeError):
        return ""


def _fmt_int(value: Any) -> str:
    """Format a numeric value as comma-separated integer.

    Returns '' for missing / unparseable inputs (None, ``""``, non-numeric strings).
    Preserves a true zero — ``0`` renders as ``"0"``, matching the
    ``_fmt_dollar`` / ``_fmt_pct`` semantics. The previous ``if not value``
    check incorrectly blanked low-liquidity rows where ``volume`` or
    ``transactionCount`` are legitimately ``0``.
    """
    if value is None or value == "":
        return ""
    try:
        return f"{int(value):,}"
    except (ValueError, TypeError):
        return ""


def _format_cell_value(value: Any) -> str:
    """Convert a cell value to its string representation for table display.

    None -> "", bool -> "Yes"/"No", list/dict -> JSON text, everything else -> str().
    """
    if value is None:
        return ""
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if isinstance(value, (list, dict)):
        try:
            return json.dumps(value)
        except (TypeError, ValueError):
            return str(value)
    return str(value)


def _decimal_or_none(value: Any) -> Optional[Decimal]:
    """Parse a decimal string or number; None when missing, malformed, or not finite."""
    if value is None or value == "":
        return None
    try:
        number = Decimal(str(value))
    except InvalidOperation:
        return None
    return number if number.is_finite() else None


def _filled_quantity(cum_qty: Any, qty: Any, leaves_qty: Any) -> Any:
    """Return cumQty when upstream reports it, else derive it as qty - leavesQty."""
    if cum_qty not in (None, ""):
        return cum_qty
    order_qty = _decimal_or_none(qty)
    leaves = _decimal_or_none(leaves_qty)
    if order_qty is None or leaves is None or not 0 <= leaves <= order_qty:
        return cum_qty
    return str(order_qty - leaves)


def _has_execution(filled_qty: Any, avg_price: Any) -> bool:
    """True when upstream reports a fill. Zero means "nothing filled yet", not a price."""
    filled = _decimal_or_none(filled_qty)
    avg = _decimal_or_none(avg_price)
    return (filled is not None and filled != 0) or (avg is not None and avg != 0)
