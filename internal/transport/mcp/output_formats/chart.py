"""Chart data output converter.

This module converts viz-json data to chart-ready format, using chartHints
metadata to determine the appropriate chart type and data transformation.
"""

import re
from typing import Any, Dict, List, Optional, Tuple

from .base import OutputConverter


class ChartDataConverter(OutputConverter):
    """
    Converts viz-json data to chart-ready format.
    
    This converter transforms table data into a simplified chart format
    that can be directly consumed by charting libraries. It uses chartHints
    metadata to determine the appropriate chart type.
    
    Use this format when:
    - User explicitly requests charts, graphs, or visualizations
    - Data is suitable for visual representation (has chartHints)
    
    Example output:
        {
            "type": "chart",
            "chartType": "barChart",
            "title": "Top Gainers",
            "data": [{"name": "AAPL", "value": 5.2}, ...]
        }
    """
    
    # Columns that typically contain category/name values
    NAME_COLUMNS = {
        "symbol", "ticker", "name", "company", "sector", "category",
        "date", "period", "quarter", "year", "time", "label"
    }
    
    # Columns that typically contain numeric values for charting
    VALUE_COLUMNS = {
        "price", "close", "value", "amount", "change", "change %",
        "change%", "percent", "%", "volume", "market cap", "weight",
        "% of total", "percentage", "actual", "estimate", "eps",
        "revenue", "gain", "loss", "return"
    }
    
    def convert(self, viz_json: Dict[str, Any]) -> Dict[str, Any]:
        """
        Convert viz-json to chart-ready format.
        
        Args:
            viz_json: The viz-json data from formatters.
        
        Returns:
            Dict with chart type, title, and transformed data.
            Falls back to markdown if no chartHints or table data.
        """
        chart_hints = self._get_chart_hints(viz_json)
        table_data = self._extract_table(viz_json)
        title = self._get_title(viz_json)

        # Chart-shaped payloads (historical bars, aggregates) are already
        # chart-ready: {"stock", "type", "title", "data": [<points>]} with no
        # chartHints. Pass them through instead of bailing out.
        raw_data = viz_json.get("data")
        if not chart_hints and isinstance(raw_data, list) and raw_data:
            return {
                "type": "chart",
                "chartType": viz_json.get("type"),
                "title": title,
                "data": raw_data,
            }

        # If no chart hints or no compatible charts, return info message
        if not chart_hints or not chart_hints.get("compatible"):
            return {
                "type": "chart",
                "chartType": None,
                "title": title,
                "message": "This data is not suitable for charting (no chartHints available).",
                "data": []
            }
        
        if not table_data:
            return {
                "type": "chart",
                "chartType": None,
                "title": title,
                "message": "No table data available for charting.",
                "data": []
            }
        
        # Get recommended chart type
        chart_type = chart_hints.get("recommended", chart_hints["compatible"][0])
        
        # Transform data based on chart type
        chart_data = self._transform_data(table_data, chart_type, chart_hints)
        
        result = {
            "type": "chart",
            "chartType": chart_type,
            "title": title,
            "data": chart_data,
            "compatible": chart_hints.get("compatible", [])
        }
        
        # Add dataKeys for grouped bar charts
        if chart_type == "groupedBar" and chart_data:
            data_keys = self._extract_data_keys(table_data, chart_data)
            if data_keys:
                result["dataKeys"] = data_keys
        
        return result
    
    def _transform_data(
        self,
        table_data: Dict[str, Any],
        chart_type: str,
        chart_hints: Dict[str, Any]
    ) -> List[Dict[str, Any]]:
        """
        Transform table data to chart-ready format based on chart type.
        
        Args:
            table_data: Dict with "headers" and "rows".
            chart_type: The target chart type.
            chart_hints: The chartHints metadata.
        
        Returns:
            List of data points in the appropriate format for the chart type.
        """
        headers = table_data.get("headers", [])
        rows = table_data.get("rows", [])
        
        if not headers or not rows:
            return []
        
        # Normalize headers for comparison
        header_map = {h.lower().strip(): i for i, h in enumerate(headers)}
        
        # Route to appropriate transformer based on chart type
        if chart_type in ("candlestick", "bar"):
            return self._transform_ohlc(headers, rows, header_map)
        elif chart_type in ("line", "area"):
            return self._transform_time_series(
                headers, rows, header_map, chart_hints.get("seriesField")
            )
        elif chart_type == "histogram":
            return self._transform_histogram(headers, rows, header_map)
        elif chart_type in ("pie", "donut"):
            return self._transform_pie(headers, rows, header_map)
        elif chart_type == "barChart":
            return self._transform_bar_chart(headers, rows, header_map)
        elif chart_type == "groupedBar":
            return self._transform_grouped_bar(headers, rows, header_map)
        elif chart_type == "radar":
            return self._transform_radar(headers, rows, header_map)
        elif chart_type == "treemap":
            return self._transform_treemap(headers, rows, header_map)
        else:
            # Default: try bar chart format
            return self._transform_bar_chart(headers, rows, header_map)
    
    def _transform_ohlc(
        self,
        headers: List[str],
        rows: List[List[Any]],
        header_map: Dict[str, int]
    ) -> List[Dict[str, Any]]:
        """Transform to OHLC format for candlestick/bar charts."""
        time_idx = self._find_column(header_map, ["date", "time", "period", "timestamp"])
        open_idx = self._find_column(header_map, ["open", "o"])
        high_idx = self._find_column(header_map, ["high", "h"])
        low_idx = self._find_column(header_map, ["low", "l"])
        close_idx = self._find_column(header_map, ["close", "c", "price"])
        
        if time_idx is None or close_idx is None:
            return []
        
        data = []
        for row in rows:
            point = {"time": str(row[time_idx]) if time_idx < len(row) else ""}
            
            if open_idx is not None and open_idx < len(row):
                point["open"] = self._parse_numeric(row[open_idx])
            if high_idx is not None and high_idx < len(row):
                point["high"] = self._parse_numeric(row[high_idx])
            if low_idx is not None and low_idx < len(row):
                point["low"] = self._parse_numeric(row[low_idx])
            if close_idx is not None and close_idx < len(row):
                point["close"] = self._parse_numeric(row[close_idx])
            
            # Only include if we have at least time and close
            if point.get("time") and point.get("close") is not None:
                data.append(point)
        
        return data
    
    def _transform_time_series(
        self,
        headers: List[str],
        rows: List[List[Any]],
        header_map: Dict[str, int],
        series_field: Optional[str] = None
    ) -> List[Dict[str, Any]]:
        """Transform to time-series format for line/area charts.

        With a ``seriesField`` hint, each point also carries its series value
        under ``series``, so points of a multi-series table stay distinguishable.
        """
        time_idx = self._find_column(header_map, ["date", "time", "period", "timestamp", "quarter", "year"])
        value_idx = self._find_value_column(headers, header_map)
        series_idx = header_map.get(series_field.lower().strip()) if series_field else None
        
        if time_idx is None or value_idx is None:
            return []
        
        data = []
        for row in rows:
            if time_idx < len(row) and value_idx < len(row):
                value = self._parse_numeric(row[value_idx])
                if value is not None:
                    point = {
                        "time": str(row[time_idx]),
                        "value": value
                    }
                    if series_idx is not None and series_idx < len(row):
                        point["series"] = str(row[series_idx])
                    data.append(point)
        
        return data
    
    def _transform_histogram(
        self,
        headers: List[str],
        rows: List[List[Any]],
        header_map: Dict[str, int]
    ) -> List[Dict[str, Any]]:
        """Transform to histogram format."""
        time_idx = self._find_column(header_map, ["date", "time", "period", "timestamp"])
        value_idx = self._find_column(header_map, ["volume", "value", "count", "amount"])
        
        if time_idx is None or value_idx is None:
            # Fall back to time series format
            return self._transform_time_series(headers, rows, header_map)
        
        data = []
        for row in rows:
            if time_idx < len(row) and value_idx < len(row):
                value = self._parse_numeric(row[value_idx])
                if value is not None:
                    data.append({
                        "time": str(row[time_idx]),
                        "value": value
                    })
        
        return data
    
    def _transform_pie(
        self,
        headers: List[str],
        rows: List[List[Any]],
        header_map: Dict[str, int]
    ) -> List[Dict[str, Any]]:
        """Transform to pie/donut format with percentage values."""
        name_idx = self._find_name_column(headers, header_map)
        
        # Prefer percentage columns for pie charts
        value_idx = self._find_column(header_map, [
            "% of total", "percentage", "percent", "%", "weight", "share"
        ])
        
        if value_idx is None:
            value_idx = self._find_value_column(headers, header_map)
        
        if name_idx is None or value_idx is None:
            return []
        
        data = []
        for row in rows:
            if name_idx < len(row) and value_idx < len(row):
                value = self._parse_numeric(row[value_idx])
                if value is not None:
                    data.append({
                        "name": str(row[name_idx]),
                        "value": value
                    })
        
        return data
    
    def _transform_bar_chart(
        self,
        headers: List[str],
        rows: List[List[Any]],
        header_map: Dict[str, int]
    ) -> List[Dict[str, Any]]:
        """Transform to categorical bar chart format."""
        name_idx = self._find_name_column(headers, header_map)
        value_idx = self._find_value_column(headers, header_map)
        
        if name_idx is None or value_idx is None:
            # Fallback: use first column as name, second numeric as value
            if len(headers) >= 2:
                name_idx = 0
                for i in range(1, len(headers)):
                    if rows and self._parse_numeric(rows[0][i]) is not None:
                        value_idx = i
                        break
        
        if name_idx is None or value_idx is None:
            return []
        
        data = []
        for row in rows:
            if name_idx < len(row) and value_idx < len(row):
                value = self._parse_numeric(row[value_idx])
                if value is not None:
                    data.append({
                        "name": str(row[name_idx]),
                        "value": value
                    })
        
        return data
    
    def _transform_grouped_bar(
        self,
        headers: List[str],
        rows: List[List[Any]],
        header_map: Dict[str, int]
    ) -> List[Dict[str, Any]]:
        """Transform to grouped bar chart format with multiple series."""
        name_idx = self._find_name_column(headers, header_map)
        
        if name_idx is None:
            name_idx = 0
        
        # Find all numeric columns (excluding the name column)
        value_indices = []
        for i, header in enumerate(headers):
            if i != name_idx:
                # Check if this column has numeric values
                for row in rows[:3]:  # Check first 3 rows
                    if i < len(row) and self._parse_numeric(row[i]) is not None:
                        value_indices.append((i, header))
                        break
        
        if not value_indices:
            return []
        
        data = []
        for row in rows:
            if name_idx < len(row):
                point = {"name": str(row[name_idx])}
                for idx, header in value_indices:
                    if idx < len(row):
                        value = self._parse_numeric(row[idx])
                        if value is not None:
                            # Use original header as key
                            point[header] = value
                data.append(point)
        
        return data
    
    def _transform_radar(
        self,
        headers: List[str],
        rows: List[List[Any]],
        header_map: Dict[str, int]
    ) -> List[Dict[str, Any]]:
        """Transform to radar chart format."""
        name_idx = self._find_column(header_map, ["subject", "metric", "category", "name"])
        value_idx = self._find_value_column(headers, header_map)
        
        if name_idx is None:
            name_idx = 0
        if value_idx is None and len(headers) > 1:
            value_idx = 1
        
        if value_idx is None:
            return []
        
        data = []
        for row in rows:
            if name_idx < len(row) and value_idx < len(row):
                value = self._parse_numeric(row[value_idx])
                if value is not None:
                    data.append({
                        "subject": str(row[name_idx]),
                        "value": value,
                        "fullMark": 100
                    })
        
        return data
    
    def _transform_treemap(
        self,
        headers: List[str],
        rows: List[List[Any]],
        header_map: Dict[str, int]
    ) -> List[Dict[str, Any]]:
        """Transform to treemap format."""
        name_idx = self._find_name_column(headers, header_map)
        size_idx = self._find_column(header_map, ["size", "value", "amount", "market cap", "weight"])
        
        if size_idx is None:
            size_idx = self._find_value_column(headers, header_map)
        
        if name_idx is None or size_idx is None:
            return []
        
        data = []
        for row in rows:
            if name_idx < len(row) and size_idx < len(row):
                size = self._parse_numeric(row[size_idx])
                if size is not None:
                    data.append({
                        "name": str(row[name_idx]),
                        "value": size
                    })
        
        return data
    
    def _find_column(
        self,
        header_map: Dict[str, int],
        candidates: List[str]
    ) -> Optional[int]:
        """Find column index by checking candidate names."""
        for candidate in candidates:
            if candidate.lower() in header_map:
                return header_map[candidate.lower()]
        return None
    
    def _find_name_column(
        self,
        headers: List[str],
        header_map: Dict[str, int]
    ) -> Optional[int]:
        """Find the best column to use as category/name."""
        # Check known name columns
        for col in ["symbol", "ticker", "name", "company", "sector", "category", "label"]:
            if col in header_map:
                return header_map[col]
        
        # Fall back to first non-numeric column
        return 0 if headers else None
    
    def _find_value_column(
        self,
        headers: List[str],
        header_map: Dict[str, int]
    ) -> Optional[int]:
        """Find the best column to use as numeric value."""
        # Check known value columns in priority order
        priority_columns = [
            "change %", "change%", "% change", "percent change",
            "price", "close", "value", "amount", "weight",
            "% of total", "percentage", "market cap"
        ]
        
        for col in priority_columns:
            if col in header_map:
                return header_map[col]
        
        # Fall back to first column with "%" or numeric-looking header
        for header in headers:
            h_lower = header.lower()
            if "%" in h_lower or any(v in h_lower for v in self.VALUE_COLUMNS):
                return header_map.get(h_lower)
        
        return None
    
    def _extract_data_keys(
        self,
        table_data: Dict[str, Any],
        chart_data: List[Dict[str, Any]]
    ) -> List[str]:
        """Extract dataKeys for grouped bar charts."""
        if not chart_data:
            return []
        
        # Get all keys except 'name'
        first_point = chart_data[0]
        return [k for k in first_point.keys() if k != "name"]
    
    def _parse_numeric(self, value: Any) -> Optional[float]:
        """
        Parse a value to numeric, handling common formats.
        
        Handles: percentages (5.2%), currency ($150.25), commas (1,234.56),
        parentheses for negatives ((100)), and suffixes (1.5B, 2.3M).
        """
        if value is None:
            return None
        
        if isinstance(value, (int, float)):
            return float(value)
        
        if not isinstance(value, str):
            value = str(value)
        
        value = value.strip()
        if not value or value in ("-", "N/A", "n/a", "--", ""):
            return None
        
        # Check for negative in parentheses: (100) -> -100
        is_negative = False
        if value.startswith("(") and value.endswith(")"):
            is_negative = True
            value = value[1:-1]
        
        # Remove currency symbols and commas
        value = re.sub(r"[$€£¥,]", "", value)
        
        # Handle percentage
        if value.endswith("%"):
            value = value[:-1]
        
        # Handle suffixes (B, M, K, T)
        multiplier = 1
        if value.endswith(("B", "b")):
            multiplier = 1_000_000_000
            value = value[:-1]
        elif value.endswith(("M", "m")):
            multiplier = 1_000_000
            value = value[:-1]
        elif value.endswith(("K", "k")):
            multiplier = 1_000
            value = value[:-1]
        elif value.endswith(("T", "t")):
            multiplier = 1_000_000_000_000
            value = value[:-1]
        
        try:
            result = float(value) * multiplier
            return -result if is_negative else result
        except (ValueError, TypeError):
            return None
