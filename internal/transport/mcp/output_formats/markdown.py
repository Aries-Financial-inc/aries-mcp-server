"""Markdown output converter.

This module converts viz-json table data to human-readable markdown format,
optimized for LLM consumption and chat interfaces.
"""

from typing import Any, Dict, List

from .base import OutputConverter


class MarkdownConverter(OutputConverter):
    """
    Converts viz-json data to markdown table format.
    
    This is the DEFAULT output format for LLM clients. Markdown tables
    are easily readable by both humans and LLMs, making them ideal for
    chat interfaces.
    
    Example output:
        {
            "type": "markdown",
            "content": "## Top Gainers (10)\\n\\n| Symbol | Price | Change |\\n|---|---|---|\\n| AAPL | 150.25 | +2.5% |"
        }
    """
    
    def convert(self, viz_json: Dict[str, Any]) -> Dict[str, Any]:
        """
        Convert viz-json to markdown format.
        
        Args:
            viz_json: The viz-json data from formatters.
        
        Returns:
            Dict with "type": "markdown" and "content" containing the
            markdown-formatted table.
        """
        table_data = self._extract_table(viz_json)
        title = self._get_title(viz_json)
        
        if not table_data:
            return {
                "type": "markdown",
                "content": f"## {title}\n\nNo data available."
            }
        
        headers = table_data.get("headers", [])
        rows = table_data.get("rows", [])
        
        if not headers:
            return {
                "type": "markdown",
                "content": f"## {title}\n\nNo data available."
            }
        
        markdown_content = self._build_markdown_table(title, headers, rows)
        
        return {
            "type": "markdown",
            "content": markdown_content
        }
    
    def _build_markdown_table(
        self, 
        title: str, 
        headers: List[str], 
        rows: List[List[Any]]
    ) -> str:
        """
        Build a markdown table string.
        
        Args:
            title: Table title for the heading.
            headers: List of column headers.
            rows: List of row data (each row is a list of cell values).
        
        Returns:
            Formatted markdown string with title and table.
        """
        lines = []
        
        # Add title as heading
        lines.append(f"## {title}")
        lines.append("")
        
        # Build header row
        escaped_headers = [self._escape_cell(str(h)) for h in headers]
        lines.append("| " + " | ".join(escaped_headers) + " |")
        
        # Build separator row
        lines.append("|" + "|".join(["---"] * len(headers)) + "|")
        
        # Build data rows
        for row in rows:
            escaped_cells = []
            for i, cell in enumerate(row):
                # Ensure we don't exceed header count
                if i < len(headers):
                    escaped_cells.append(self._escape_cell(str(cell) if cell is not None else ""))
            
            # Pad with empty cells if row is shorter than headers
            while len(escaped_cells) < len(headers):
                escaped_cells.append("")
            
            lines.append("| " + " | ".join(escaped_cells) + " |")
        
        return "\n".join(lines)
    
    def _escape_cell(self, value: str) -> str:
        """
        Escape special characters in a markdown table cell.
        
        Args:
            value: The cell value to escape.
        
        Returns:
            Escaped string safe for markdown tables.
        """
        if not value:
            return ""
        
        # Escape pipe characters (table delimiter)
        value = value.replace("|", "\\|")
        
        # Replace newlines with spaces (markdown tables don't support multi-line cells)
        value = value.replace("\n", " ").replace("\r", " ")
        
        # Collapse multiple spaces
        while "  " in value:
            value = value.replace("  ", " ")
        
        return value.strip()
