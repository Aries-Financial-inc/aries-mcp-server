"""Viz-JSON output converter (passthrough).

This module provides a passthrough converter that returns viz-json data
unchanged, maintaining backward compatibility with existing frontend
rendering systems.
"""

from typing import Any, Dict

from .base import OutputConverter


class VizJsonConverter(OutputConverter):
    """
    Passthrough converter that returns viz-json unchanged.
    
    This converter is used when output_type=1 (VIZ_JSON) is requested.
    It simply returns the viz-json data as-is, maintaining full backward
    compatibility with existing frontend/UI rendering systems.
    
    Use this format when:
    - User explicitly asks for table display or UI components
    - Frontend needs structured data for rendering
    - Preserving chartHints metadata is important
    
    Example output (unchanged from input):
        {
            "table": {
                "type": "table",
                "title": "Top Gainers (10)",
                "data": {"headers": [...], "rows": [...]}
            },
            "chartHints": {...}
        }
    """
    
    def convert(self, viz_json: Dict[str, Any]) -> Dict[str, Any]:
        """
        Return viz-json data unchanged (passthrough).
        
        Args:
            viz_json: The viz-json data from formatters.
        
        Returns:
            The same viz-json data, unchanged.
        """
        return viz_json
