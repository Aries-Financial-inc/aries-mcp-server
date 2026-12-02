"""Viz-JSON formatters for calendar-related tools.

This module provides formatters for economics calendar and historical indicators.
"""

import json
from datetime import datetime, timezone
from typing import Any, Dict, List

from internal.transport.mcp.formatters._format_helpers import US_EASTERN, _fmt_date
from internal.transport.mcp.formatters.chart_hints import (
    DataCategory,
    with_chart_hints,
)


def _empty_table_result(title: str, message: str) -> Dict[str, Any]:
    """A single-row message table for an empty or unavailable result."""
    table = {
        "type": "table",
        "title": title,
        "data": {"headers": ["Message"], "rows": [[message]]},
    }
    return with_chart_hints(table, DataCategory.KEY_VALUE)


def _event_utc_to_eastern(event: Dict[str, Any]) -> Dict[str, Any]:
    """Convert an event's UTC date/time pair to US Eastern (America/New_York).

    The calendar API returns event times in UTC. Returns a copy of the event
    with ``date`` and ``time`` shifted to Eastern (the date moves too when the
    conversion crosses midnight) and the time suffixed with ``ET``. Events
    without a parseable date+time are returned unchanged.
    """
    date_str = event.get("date")
    time_str = event.get("time")
    if not date_str or not time_str:
        return event
    # Captured Calendar-category entries (e.g. UN General Assembly) use
    # midnight without establishing a scheduled release time. Preserve the
    # source date instead of asserting a previous-day ET schedule or "all day".
    # A genuine midnight release in another category still converts normally.
    if (
        time_str == "00:00:00"
        and str(event.get("category", "")).strip().casefold() == "calendar"
    ):
        converted = dict(event)
        converted["time"] = "00:00:00 (source time; not timezone-converted)"
        return converted
    try:
        dt_utc = datetime.strptime(f"{date_str} {time_str}", "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
    except (ValueError, TypeError):
        return event
    dt_et = dt_utc.astimezone(US_EASTERN)
    converted = dict(event)
    converted["date"] = dt_et.strftime("%Y-%m-%d")
    converted["time"] = dt_et.strftime("%H:%M:%S ET")
    return converted


def format_economics_calendar(data: Any) -> Dict[str, Any]:
    """
    Format economics calendar response to viz-json table format.

    Economics calendar events are key-value data with no chart compatibility.

    Args:
        data: API response (list or dict with events and importantDates)

    Returns:
        Dict with 'table' and 'chartHints' (None for key-value data)
    """
    events = []
    important_dates: List[str] = []

    if isinstance(data, list):
        events = data
    elif isinstance(data, dict):
        events = data.get("events", data.get("data", data.get("items", [])))
        important_dates = data.get("importantDates", [])
        if isinstance(events, dict):
            events = [events]

    if not events:
        return _empty_table_result("Economics Calendar", "No economic events found")

    events = [_event_utc_to_eastern(e) if isinstance(e, dict) else e for e in events]

    # Define preferred column order for economics calendar
    preferred_columns = [
        "date",
        "time",
        "country",
        "event",
        "category",
        "importance",
        "actual",
        "previous",
        "forecast",
        "teForecast",
        "reference",
        "unit",
        "source",
    ]

    # Build headers based on available fields, preferring our order
    if isinstance(events[0], dict):
        # Union over all events: the first is often a sparse all-day item
        # (no actual/previous/unit), which used to drop those columns for every row.
        available_keys = list(dict.fromkeys(k for e in events if isinstance(e, dict) for k in e))
        # Start with preferred columns that exist
        headers = [col for col in preferred_columns if col in available_keys]
        # Add any remaining columns not in preferred list (excluding internal fields)
        excluded_fields = {"calendarID", "sourceUrl", "lastUpdate", "referenceDate", "ticker", "symbol"}
        for key in available_keys:
            if key not in headers and key not in excluded_fields:
                headers.append(key)

        rows = []
        for event in events:
            row = []
            for header in headers:
                value = event.get(header, "")
                if header == "date":
                    row.append(_fmt_date(value))
                elif value is None:
                    row.append("")
                elif isinstance(value, bool):
                    row.append("Yes" if value else "No")
                elif isinstance(value, (list, dict)):
                    try:
                        row.append(json.dumps(value))
                    except (TypeError, ValueError):
                        row.append(str(value))
                else:
                    row.append(str(value))
            rows.append(row)
    else:
        headers = ["Event"]
        rows = [[str(event)] for event in events]

    # Include a date only when every displayed event shares it after conversion.
    default_title = f"Economics Calendar ({len(events)} events)"
    if events and isinstance(events[0], dict) and "date" in events[0]:
        first_date = events[0].get("date", "")
        if first_date and all(
            isinstance(event, dict) and event.get("date") == first_date
            for event in events
        ):
            default_title = f"Economics Calendar - {first_date} ({len(events)} events)"

    table = {
        "type": "table",
        "title": default_title,
        "data": {
            "headers": headers,
            "rows": rows
        }
    }

    # Add important dates as metadata if available
    if important_dates:
        table["metadata"] = {
            "importantDates": important_dates
        }

    return with_chart_hints(table, DataCategory.KEY_VALUE)


def format_historical_economic_indicator(data: Any, symbol: str) -> Dict[str, Any]:
    """
    Format historical economic indicator response to viz-json table format.

    Historical indicator data is time-series - can be shown as line/area charts.

    Args:
        data: API response with historical data
        symbol: The economic indicator symbol

    Returns:
        Dict with 'table' and 'chartHints' for time-series charts
    """
    # Handle various response formats
    records = []
    if isinstance(data, list):
        records = data
    elif isinstance(data, dict):
        records = data.get("data", data.get("values", data.get("items", [])))
        if isinstance(records, dict):
            records = [records]

    if not records:
        return _empty_table_result(
            f"Historical Economic Indicator ({symbol})",
            f"No observations returned for symbol {symbol}; the source may not carry it.",
        )

    headers = ["Date", "Value", "Category", "Frequency"]
    rows = []
    for record in records:
        if not isinstance(record, dict):
            continue
        # dateTime may be ISO string or unix timestamp
        raw_date = record.get("dateTime", "")
        if isinstance(raw_date, str) and "T" in raw_date:
            raw_date = raw_date.split("T")[0]
        elif isinstance(raw_date, (int, float)):
            try:
                raw_date = datetime.fromtimestamp(raw_date, tz=timezone.utc).strftime("%Y-%m-%d")
            except (ValueError, TypeError, OSError):
                raw_date = str(raw_date)
        rows.append([
            _fmt_date(raw_date) if raw_date else "",
            str(record.get("value", "")),
            str(record.get("category", "")),
            str(record.get("frequency", "")),
        ])

    table = {
        "type": "table",
        "title": f"Historical Economic Indicator ({symbol})",
        "data": {"headers": headers, "rows": rows}
    }
    return with_chart_hints(table, DataCategory.TIME_SERIES, recommended="line")
