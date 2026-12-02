"""Output type definitions for MCP tool responses.

This module defines the OutputType enum that specifies the available
output formats for MCP tool responses.
"""

from enum import IntEnum


class OutputType(IntEnum):
    """
    Output format types for MCP tool responses.
    
    LLM clients (Claude, GPT, etc.) can request data in different formats
    based on their needs:
    
    Attributes:
        MARKDOWN: Human-readable markdown tables (DEFAULT for LLMs).
                  Best for chat interfaces where LLMs present data to users.
        VIZ_JSON: Structured viz-json for frontend/UI rendering.
                  Use when user asks for table display or UI components.
        CHART_DATA: Chart-ready data format for visualizations.
                    Use when user explicitly requests charts/graphs.
    
    Example:
        >>> output_type = OutputType.MARKDOWN  # Default
        >>> output_type = OutputType(0)  # Same as MARKDOWN
        >>> output_type = OutputType(1)  # VIZ_JSON
    """
    MARKDOWN = 0
    VIZ_JSON = 1
    CHART_DATA = 2
