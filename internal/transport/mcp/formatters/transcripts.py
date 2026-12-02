"""Viz-JSON formatters for transcripts tools.

This module provides formatters for stock transcripts, earnings call live events,
and investor presentations.
"""

from typing import Any, Dict, List

from internal.transport.mcp.formatters._format_helpers import (
    _fmt_date,
    _fmt_quarter,
    _fmt_year,
)
from internal.transport.mcp.formatters.chart_hints import (
    DataCategory,
    with_chart_hints,
)


def format_list_stock_transcripts(data: Any) -> Dict[str, Any]:
    """
    Format list_stock_transcripts response to viz-json table format.

    Args:
        data: API response dict with 'symbol' and 'transcripts' list

    Returns:
        Dict with 'table' and 'chartHints' keys
    """
    items: List[Dict[str, Any]] = []
    symbol = "Unknown"

    if isinstance(data, dict):
        symbol = data.get("symbol", "Unknown")
        raw = data.get("transcripts", [])
        items = raw if isinstance(raw, list) else []

    if not items:
        table = {
            "type": "table",
            "title": f"Stock Transcripts - {symbol}",
            "data": {
                "headers": ["Message"],
                "rows": [["No transcripts available"]],
            },
        }
        return with_chart_hints(table, DataCategory.KEY_VALUE)

    # "ID" leads the row because get_transcript takes that id and nothing else
    # can be derived into it. The column used to be dropped here while the
    # registry advertised it, which left the pair as a dead end: list the
    # transcripts, then have no id to read one with.
    headers = ["ID", "Title", "Quarter", "Year", "Time"]
    rows = []
    for item in items:
        if not isinstance(item, dict):
            rows.append([str(item), "", "", "", ""])
            continue
        rows.append([
            item.get("id", ""),
            item.get("title", ""),
            _fmt_quarter(item.get("quarter")),
            _fmt_year(item.get("year")),
            _fmt_date(item.get("time"), with_time=True),
        ])

    table = {
        "type": "table",
        "title": f"Stock Transcripts - {symbol} ({len(rows)} transcripts)",
        "data": {
            "headers": headers,
            "rows": rows,
        },
    }
    return with_chart_hints(table, DataCategory.KEY_VALUE)


def format_transcript(data: Any) -> Dict[str, Any]:
    """
    Format get_transcript response to a single grouped table.

    Layout: ``["Speaker", "Detail"]`` with metadata + participants up top and
    each speaker's first speech as a parent row, with their additional speeches
    on continuation rows (empty ``Speaker`` column).

    Args:
        data: API response dict with 'participant', 'transcript', 'symbol', etc.

    Returns:
        Dict with 'table' and 'chartHints' keys
    """
    if not isinstance(data, dict):
        table = {
            "type": "table",
            "title": "Earnings Call Transcript",
            "data": {
                "headers": ["Message"],
                "rows": [["No transcript data available"]],
            },
        }
        return with_chart_hints(table, DataCategory.KEY_VALUE)

    symbol = data.get("symbol", "Unknown")
    title = data.get("title") or f"Transcript - {symbol}"
    audio_url = data.get("audio", "")
    participants: List[Dict[str, Any]] = data.get("participant", []) or []
    segments: List[Dict[str, Any]] = data.get("transcript", []) or []

    metadata_lines = [
        f"Title: {title}",
        f"Symbol: {symbol}  ·  Quarter: {_fmt_quarter(data.get('quarter'))}  ·  Year: {_fmt_year(data.get('year'))}",
        f"Time: {_fmt_date(data.get('time'), with_time=True)}",
    ]
    if audio_url:
        metadata_lines.append(f"Audio: {audio_url}")
    metadata_lines.append(f"Speakers: {len(participants)}  ·  Segments: {len(segments)}")

    rows: List[List[str]] = [["[Metadata]", "\n".join(metadata_lines)]]

    if participants:
        participant_lines = []
        for p in participants:
            if not isinstance(p, dict):
                continue
            name = p.get("name", "")
            role = p.get("role", "")
            description = p.get("description", "")
            label = description or role or ""
            participant_lines.append(f"{name} — {label}".rstrip(" —"))
        rows.append(["[Participants]", "\n".join(participant_lines)])

    if segments:
        rows.append(["─── Transcript ───", ""])
        for seg in segments:
            if not isinstance(seg, dict):
                continue
            speaker = seg.get("name", "")
            session = seg.get("session", "")
            speeches = seg.get("speech", []) or []
            label = f"{speaker} ({session})" if session else speaker
            if not speeches:
                rows.append([label, ""])
                continue
            rows.append([label, speeches[0]])
            for speech in speeches[1:]:
                rows.append(["", speech])

    table = {
        "type": "table",
        "title": title,
        "data": {
            "headers": ["Speaker", "Detail"],
            "rows": rows,
        },
    }
    return with_chart_hints(table, DataCategory.KEY_VALUE)


def format_earnings_call_live(data: Any) -> Dict[str, Any]:
    """
    Format get_earnings_call_live response to viz-json table format.

    Args:
        data: API response dict with 'event' list

    Returns:
        Dict with 'table' and 'chartHints' keys
    """
    items: List[Dict[str, Any]] = []

    if isinstance(data, list):
        items = data
    elif isinstance(data, dict):
        raw = data.get("event", [])
        items = raw if isinstance(raw, list) else []

    if not items:
        table = {
            "type": "table",
            "title": "Earnings Call Live Events",
            "data": {
                "headers": ["Message"],
                "rows": [["No live earnings call events found"]],
            },
        }
        return with_chart_hints(table, DataCategory.KEY_VALUE)

    headers = ["Symbol", "Event", "Time", "Quarter", "Year"]
    rows = []
    for item in items:
        if not isinstance(item, dict):
            rows.append([str(item), "", "", "", ""])
            continue
        rows.append([
            item.get("symbol", ""),
            item.get("event", ""),
            _fmt_date(item.get("time"), with_time=True),
            _fmt_quarter(item.get("quarter")),
            _fmt_year(item.get("year")),
        ])

    table = {
        "type": "table",
        "title": f"Earnings Call Live Events ({len(rows)} events)",
        "data": {
            "headers": headers,
            "rows": rows,
        },
    }
    return with_chart_hints(table, DataCategory.KEY_VALUE)


def format_presentation(data: Any) -> Dict[str, Any]:
    """
    Format get_presentation response to viz-json table format.

    Args:
        data: API response dict with 'symbol' and 'res' list of presentation slides

    Returns:
        Dict with 'table' and 'chartHints' keys
    """
    items: List[Dict[str, Any]] = []
    symbol = "Unknown"

    if isinstance(data, dict):
        symbol = data.get("symbol", "Unknown")
        raw = data.get("res", [])
        items = raw if isinstance(raw, list) else []

    if not items:
        table = {
            "type": "table",
            "title": f"Investor Presentations - {symbol}",
            "data": {
                "headers": ["Message"],
                "rows": [["No presentations available"]],
            },
        }
        return with_chart_hints(table, DataCategory.KEY_VALUE)

    headers = ["Title", "Quarter", "Year", "Date", "URL"]
    rows = []
    for item in items:
        if not isinstance(item, dict):
            rows.append([str(item), "", "", "", ""])
            continue
        rows.append([
            item.get("title", ""),
            _fmt_quarter(item.get("quarter")),
            _fmt_year(item.get("year")),
            _fmt_date(item.get("atTime"), with_time=True),
            item.get("url", ""),
        ])

    table = {
        "type": "table",
        "title": f"Investor Presentations - {symbol} ({len(rows)} presentations)",
        "data": {
            "headers": headers,
            "rows": rows,
        },
    }
    return with_chart_hints(table, DataCategory.KEY_VALUE)
