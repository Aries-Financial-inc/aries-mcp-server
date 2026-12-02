"""Technical Analysis Tools for Finance.dev API.

This module contains technical analysis-related tools including pattern recognition,
support/resistance levels, and technical indicators.
"""

import math
from typing import Any, Dict, Optional

import httpx

from internal.config import get_config
from internal.infra.finance_api.http_context import get_http_metadata
from internal.infra.observability import get_logger
from internal.transport.mcp.formatters.technical import (
    format_aggregate_technical_indicator,
    format_pattern_recognition,
    format_support_resistance,
    format_technical_indicator,
)
from internal.transport.mcp.output_formats import format_output
from .tool_contract import build_error_envelope
from .tools_common import (
    api_request,
    date_to_end_of_day_timestamp,
    date_to_market_close_timestamp,
    date_to_market_open_timestamp,
    date_to_start_of_day_timestamp,
    normalize_resolution,
    trim_series_to_window,
)
from .tool_description_registry import tool_options
from .tools_error_handler import safe_tool
from .server import mcp

logger = get_logger(__name__)


@mcp.tool(**tool_options("get_pattern_recognition"))
@safe_tool
async def get_pattern_recognition(symbol: str, resolution: str, output_type: int = 0) -> Dict[str, Any]:
    """
    Args:
        symbol: The trading symbol (e.g., AAPL, MSFT)
        resolution: Chart resolution default is D. Time resolution (e.g., "1", "5", "15", "60", "D", "W", "M")
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    params = {"symbol": symbol, "resolution": normalize_resolution(resolution)}
    response = await api_request("GET", "/v1/scan/pattern", params=params if params else None)
    response.raise_for_status()
    data = response.json()
    return format_output(format_pattern_recognition(data), output_type)


@mcp.tool(**tool_options("get_support_resistance"))
@safe_tool
async def get_support_resistance(symbol: str, resolution: str, output_type: int = 0) -> Dict[str, Any]:
    """
    Args:
        symbol: The trading symbol (e.g., AAPL, MSFT)
        resolution: Chart resolution default is D. Time resolution (e.g., "1", "5", "15", "60", "D", "W", "M")
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    params = {"symbol": symbol, "resolution": normalize_resolution(resolution)}
    response = await api_request("GET", "/v1/scan/support-resistance", params=params)
    response.raise_for_status()
    data = response.json()
    return format_output(format_support_resistance(data), output_type)


@mcp.tool(**tool_options("get_aggregate_technical_indicator"))
@safe_tool
async def get_aggregate_technical_indicator(symbol: str, resolution: str, output_type: int = 0) -> Dict[str, Any]:
    """
    Args:
        symbol: The trading symbol (e.g., AAPL, MSFT)
        resolution: Chart resolution default is D. Time resolution (e.g., "1", "5", "15", "60", "D", "W", "M")
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    params = {"symbol": symbol, "resolution": normalize_resolution(resolution)}
    response = await api_request("GET", "/v1/scan/technical-indicator", params=params)
    response.raise_for_status()
    data = response.json()
    return format_output(format_aggregate_technical_indicator(data), output_type)


def _warmup_pad_days(resolution: str, warmup_bars: int) -> int:
    """Calendar days of lookback needed to cover ``warmup_bars`` at ``resolution``.

    Daily/intraday use ~5 trading days per 7 calendar days plus holiday slack.
    """
    if resolution == "W":
        return warmup_bars * 7 + 14
    if resolution == "M":
        return warmup_bars * 31 + 31
    if resolution == "D":
        return math.ceil(warmup_bars * 7 / 5) + 7
    minutes = int(resolution) if resolution.isdigit() else 60
    bars_per_day = max(1, 390 // minutes)
    return math.ceil(warmup_bars / bars_per_day * 7 / 5) + 5


def _insufficient_history_error(
    e: httpx.HTTPStatusError,
    indicator: str,
    symbol: str,
    resolution: str,
    from_date: str,
    to_date: str,
) -> Dict[str, Any]:
    """Build the error envelope for an upstream 500 caused by too little history."""
    return build_error_envelope(
        exc=e,
        http_meta=get_http_metadata(),
        code="IndicatorUnavailable",
        failure_stage="upstream",
        retryable=False,
        message_safe=(
            f"Upstream could not compute {indicator.upper()} for {symbol} "
            f"({resolution}) over {from_date}..{to_date}. This usually means "
            f"too little price history for the indicator period — widen "
            f"from_date or reduce timeperiod, then retry."
        ),
    )


@mcp.tool(**tool_options("get_technical_indicator_data"))
@safe_tool
async def get_technical_indicator_data(
    symbol: str,
    indicator: str,
    from_date: str,
    to_date: str,
    resolution: str = "D",
    timeperiod: Optional[int] = None,
    fast_period: Optional[int] = None,
    slow_period: Optional[int] = None,
    signal_period: Optional[int] = None,
    output_type: int = 0,
) -> Dict[str, Any]:
    """
    Args:
        symbol: The trading symbol (e.g., AAPL, MSFT)
        indicator: The technical indicator name (e.g., RSI, MACD, Bollinger Bands)
        from_date: default is 30 days ago. Start date in YYYY-MM-DD format (e.g., "2026-01-13")
        to_date: default is today. End date in YYYY-MM-DD format (e.g., "2026-02-13")
        resolution: default is D. Time resolution (e.g., "1", "5", "15", "60", "D", "W", "M")
        timeperiod: default is 14. Period for SMA/RSI/BBANDS (optional)
        fast_period: default is 12. MACD fast period (optional)
        slow_period: default is 26. MACD slow period (optional)
        signal_period: default is 9. MACD signal period (optional)
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    resolution = normalize_resolution(resolution)
    from_timestamp = date_to_market_open_timestamp(from_date)
    to_timestamp = date_to_market_close_timestamp(to_date)

    # The user's window is a DISPLAY window, but upstream treats `from` as the
    # calculation start: a window shorter than the indicator's period has too
    # few warm-up bars and upstream 500s (e.g. RSI-14 over 10 sessions). Pad
    # `from` back far enough to cover the warm-up, then trim the response.
    warmup_bars = max(timeperiod or 14, (slow_period or 26) + (signal_period or 9))
    # Smoothing indicators need a long warm-up to converge (plan 41/23 M7; off until D4).
    smoothing = indicator.strip().upper() in {"RSI", "EMA", "MACD"}
    if smoothing and get_config().server.indicator_long_warmup_enabled:
        warmup_bars = max(warmup_bars, 150)
    padded_from = from_timestamp - _warmup_pad_days(resolution, warmup_bars) * 86400

    params = {
        "symbol": symbol,
        "resolution": resolution,
        "indicator": indicator,
        "from": padded_from,
        "to": to_timestamp,
    }
    if timeperiod:
        params["timeperiod"] = timeperiod
    if fast_period:
        params["fast_period"] = fast_period
    if slow_period:
        params["slow_period"] = slow_period
    if signal_period:
        params["signal_period"] = signal_period

    try:
        response = await api_request("GET", "/v1/indicator", params=params)
        response.raise_for_status()
    except httpx.HTTPStatusError as e:
        # Only a plain 500 gets the insufficient-history diagnosis — that is
        # how upstream reports it. Transient 502/503/504 keep their HTTP
        # identity via safe_tool so callers don't "fix" their dates during an
        # outage.
        if e.response.status_code == 500:
            return _insufficient_history_error(
                e, indicator, symbol, resolution, from_date, to_date
            )
        raise
    data = response.json()
    # Trim the padded response back to the caller's display window. Bounds are
    # whole ET days (not market open/close) so pre/post-market intraday bars
    # inside the requested dates survive.
    data = trim_series_to_window(
        data,
        date_to_start_of_day_timestamp(from_date),
        date_to_end_of_day_timestamp(to_date),
    )
    return format_output(format_technical_indicator(data, indicator), output_type)
