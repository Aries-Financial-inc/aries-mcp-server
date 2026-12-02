"""Factory for output converters and public API.

This module provides the OutputConverterFactory for creating converter
instances and the public format_output() function that tools use to
convert their viz-json output to the requested format.
"""

from typing import Any, Dict, Type

from .base import OutputConverter
from .chart import ChartDataConverter
from .markdown import MarkdownConverter
from .types import OutputType
from .vizjson import VizJsonConverter


class OutputConverterFactory:
    """
    Factory for creating output converter instances.
    
    Following the Factory Pattern, this class encapsulates the logic
    for instantiating the appropriate converter based on output type.
    
    This enables:
    - Open/Closed Principle: Add new formats without modifying existing code
    - Dependency Inversion: Tools depend on the factory, not concrete converters
    
    Example:
        >>> factory = OutputConverterFactory()
        >>> converter = factory.get_converter(OutputType.MARKDOWN)
        >>> result = converter.convert(viz_json)
    """
    
    # Mapping of output types to converter classes
    _converters: Dict[OutputType, Type[OutputConverter]] = {
        OutputType.MARKDOWN: MarkdownConverter,
        OutputType.VIZ_JSON: VizJsonConverter,
        OutputType.CHART_DATA: ChartDataConverter,
    }
    
    # Cache for converter instances (converters are stateless)
    _instances: Dict[OutputType, OutputConverter] = {}
    
    @classmethod
    def get_converter(cls, output_type: OutputType) -> OutputConverter:
        """
        Get a converter instance for the specified output type.
        
        Converters are cached since they are stateless.
        
        Args:
            output_type: The desired output format.
        
        Returns:
            An OutputConverter instance for the specified type.
        
        Raises:
            ValueError: If the output type is not supported.
        """
        if output_type not in cls._converters:
            raise ValueError(
                f"Unsupported output type: {output_type}. "
                f"Supported types: {list(cls._converters.keys())}"
            )
        
        # Return cached instance or create new one
        if output_type not in cls._instances:
            cls._instances[output_type] = cls._converters[output_type]()
        
        return cls._instances[output_type]
    
    @classmethod
    def register_converter(
        cls,
        output_type: OutputType,
        converter_class: Type[OutputConverter]
    ) -> None:
        """
        Register a new converter class for an output type.
        
        This enables extension without modifying existing code
        (Open/Closed Principle).
        
        Args:
            output_type: The output type to register.
            converter_class: The converter class to use.
        """
        cls._converters[output_type] = converter_class
        # Clear cached instance if exists
        cls._instances.pop(output_type, None)


def format_output(viz_json: Dict[str, Any], output_type: int = 0) -> Dict[str, Any]:
    """
    Convert viz-json output to the requested format.
    
    This is the main public API that tools call to format their output.
    It wraps the existing viz-json output from formatters and converts
    it to the format requested by the LLM client.
    
    Args:
        viz_json: The viz-json data from existing formatters.
                 Expected structure:
                 {
                     "table": {"type": "table", "title": "...", "data": {...}},
                     "chartHints": {...} or None
                 }
        output_type: The desired output format (default: 0 = markdown).
                    - 0: Markdown (human-readable, DEFAULT for LLMs)
                    - 1: Viz-JSON (for frontend/UI rendering)
                    - 2: Chart data (for visualizations)
    
    Returns:
        Dict containing the converted output in the requested format.
    
    Example:
        >>> from internal.transport.mcp.output_formats import format_output
        >>> 
        >>> # In a tool function:
        >>> viz_json = format_top_gainers(data)  # Existing formatter
        >>> return format_output(viz_json, output_type)  # Convert to requested format
    
    Output formats:
        Markdown (output_type=0):
            {"type": "markdown", "content": "## Title\\n\\n| Col1 | Col2 |\\n|---|---|\\n| val1 | val2 |"}
        
        Viz-JSON (output_type=1):
            {"table": {...}, "chartHints": {...}}  # Unchanged
        
        Chart Data (output_type=2):
            {"type": "chart", "chartType": "barChart", "title": "...", "data": [...]}
    """
    # Validate and convert output_type to enum
    try:
        output_type_enum = OutputType(output_type)
    except ValueError:
        # Invalid output_type, default to markdown
        output_type_enum = OutputType.MARKDOWN
    
    # Get converter and convert
    converter = OutputConverterFactory.get_converter(output_type_enum)
    return converter.convert(viz_json)
