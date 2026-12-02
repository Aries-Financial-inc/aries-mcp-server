"""Output format converters for MCP tool responses.

This module provides utilities to convert viz-json output from existing
formatters to different output formats based on LLM client preferences.

Public API:
    format_output(viz_json, output_type) - Main function tools use to format output
    OutputType - Enum defining available output formats

Example usage in tools:
    from internal.transport.mcp.output_formats import format_output
    
    @mcp.tool()
    async def get_top_gainers(limit: int = 10, output_type: int = 0):
        # ... fetch data ...
        viz_json = format_top_gainers(data)  # Existing formatter
        return format_output(viz_json, output_type)  # Convert to requested format

Output Types:
    0 (MARKDOWN)   - Human-readable markdown tables (DEFAULT for LLMs)
    1 (VIZ_JSON)   - Structured viz-json for frontend/UI rendering
    2 (CHART_DATA) - Chart-ready data for visualizations
"""

from .factory import format_output, OutputConverterFactory
from .types import OutputType

# Also export base class and converters for extension/testing
from .base import OutputConverter
from .markdown import MarkdownConverter
from .vizjson import VizJsonConverter
from .chart import ChartDataConverter

__all__ = [
    # Primary public API
    "format_output",
    "OutputType",
    
    # Factory for advanced usage
    "OutputConverterFactory",
    
    # Base class and converters for extension/testing
    "OutputConverter",
    "MarkdownConverter",
    "VizJsonConverter",
    "ChartDataConverter",
]
