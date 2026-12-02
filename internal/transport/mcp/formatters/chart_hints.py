"""Chart hints metadata for viz-json responses.

This module provides utilities to generate lean chartHints metadata that tells
the LLM which chart types are compatible with the data, enabling it to
construct chart viz-json when users request visualizations.

The LLM receives full chart construction rules via its system prompt
(visualization_handling.py). chartHints only needs to convey:
- category: the data category (for the LLM to look up rules)
- compatible: list of chart types that work with this data
- recommended: the best chart type for this data
- unit (optional): value unit for axis labels (e.g., "%", "$")
- seriesField (optional): grouping dimension for grouped/stacked bars

Aligns with:
- Frontend: src/components/Toolbar/AiChatbox/components/visualizations/viz-json-schema.ts
- Chatbot: prompts/system/visualization_handling.py
"""

from enum import Enum
from typing import Any, Dict, List, Optional


class DataCategory(Enum):
    """Categories of data that determine compatible chart types.

    Uses canonical type names only. Legacy aliases (e.g., barChart→bar,
    donut→pie, radialBar→gauge) are handled by the frontend.
    """

    # OHLCV time-series data (stocks, indices bars)
    # Compatible: candlestick, line, area_price, baseline, bar
    OHLCV = "ohlcv"

    # Single-value time-series data (estimates, economic indicators)
    # Compatible: line, area_price, baseline, bar
    TIME_SERIES = "time_series"

    # Distribution/allocation data (sector exposure, holdings breakdown)
    # Compatible: pie, bar, treemap, gauge
    DISTRIBUTION = "distribution"

    # Comparison data (ratings, surprises, year-over-year)
    # Compatible: bar, radar
    COMPARISON = "comparison"

    # Geographic data (country-level distributions, regional breakdowns)
    # Compatible: choropleth, bubblemap, bar, pie
    GEOGRAPHIC = "geographic"

    # Correlation (two numeric variables)
    # Compatible: line
    CORRELATION = "correlation"

    # Single metric/score data (sentiment scores, targets)
    # Compatible: gauge, bar
    METRICS = "metrics"

    # Key-value profile data (company info, single records)
    # No charts - table only
    KEY_VALUE = "key_value"


# Canonical chart types only. Legacy names (barChart, donut, groupedBar,
# stackedBar, radialBar, histogram, stepLine, lineWithMarkers, hollowCandle,
# heikinAshi, hlcArea, volumeCandle, highLow, funnel, composed, scatter)
# are handled as aliases by the frontend.
CATEGORY_CHARTS: Dict[DataCategory, List[str]] = {
    DataCategory.OHLCV: [
        "candlestick",
        "line",
        "area_price",
        "baseline",
        "bar",
    ],
    DataCategory.TIME_SERIES: [
        "line",
        "area_price",
        "baseline",
        "bar",
    ],
    DataCategory.DISTRIBUTION: [
        "pie",
        "bar",
        "treemap",
        "gauge",
    ],
    DataCategory.COMPARISON: [
        "bar",
        "radar",
    ],
    DataCategory.GEOGRAPHIC: [
        "choropleth",
        "bubblemap",
        "bar",
        "pie",
    ],
    DataCategory.CORRELATION: [
        "line",
    ],
    DataCategory.METRICS: [
        "gauge",
        "bar",
    ],
    DataCategory.KEY_VALUE: [],
}

# Chart types that require Plotly RenderSpec format instead of legacy viz-json.
RENDER_SPEC_TYPES = {"choropleth", "bubblemap", "waterfall", "violin", "indicator", "bullet", "histogram", "ohlc", "parcoords"}


def get_chart_hints(
    category: DataCategory,
    recommended: Optional[str] = None,
    unit: Optional[str] = None,
    series_field: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    """
    Generate lean chartHints metadata for a data category.

    The LLM receives full chart construction rules via its system prompt.
    chartHints only conveys metadata: category, compatible types, recommended
    type, and optional unit/seriesField hints.

    Args:
        category: The DataCategory that describes the data shape.
        recommended: Optional override for the recommended chart type.
                    If not provided, uses the first compatible chart.
        unit: Optional unit string for axis labels (e.g., "%", "$", "shares").
        series_field: Optional field name for grouping in grouped/stacked bars.

    Returns:
        Dict with 'category', 'compatible', 'recommended', and optional
        'unit'/'seriesField' fields, or None for KEY_VALUE category.

    Example:
        >>> get_chart_hints(DataCategory.DISTRIBUTION, recommended="pie", unit="%")
        {
            "category": "distribution",
            "compatible": ["pie", "bar", "treemap", "gauge"],
            "recommended": "pie",
            "unit": "%"
        }
    """
    compatible = CATEGORY_CHARTS.get(category, [])

    if not compatible:
        return None

    if recommended and recommended not in compatible:
        recommended = compatible[0]

    hints: Dict[str, Any] = {
        "category": category.value,
        "compatible": compatible,
        "recommended": recommended or compatible[0],
    }
    if unit:
        hints["unit"] = unit
    if series_field:
        hints["seriesField"] = series_field

    render_spec = [c for c in compatible if c in RENDER_SPEC_TYPES]
    if render_spec:
        hints["renderSpecTypes"] = render_spec

    return hints


def with_chart_hints(
    table_viz: Dict[str, Any],
    category: DataCategory,
    recommended: Optional[str] = None,
    unit: Optional[str] = None,
    series_field: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Wrap a table viz-json with chartHints metadata.

    Args:
        table_viz: The table viz-json dict (with type, title, data)
        category: The DataCategory for chart compatibility
        recommended: Optional recommended chart type
        unit: Optional unit string for axis labels (e.g., "%", "$")
        series_field: Optional field name for grouping dimension

    Returns:
        Dict with 'table' and 'chartHints' keys

    Example:
        >>> table = {"type": "table", "title": "...", "data": {...}}
        >>> with_chart_hints(table, DataCategory.DISTRIBUTION, "pie", unit="%")
        {"table": {"type": "table", ...}, "chartHints": {"category": "distribution", "compatible": [...], "recommended": "pie", "unit": "%"}}
    """
    return {
        "table": table_viz,
        "chartHints": get_chart_hints(category, recommended, unit, series_field),
    }
