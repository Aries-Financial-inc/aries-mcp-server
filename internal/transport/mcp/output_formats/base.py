"""Abstract base class for output converters.

This module defines the OutputConverter interface that all concrete
converters must implement, following the Liskov Substitution Principle.
"""

from abc import ABC, abstractmethod
from typing import Any, Dict, Optional


class OutputConverter(ABC):
    """
    Abstract base class for output format converters.
    
    All concrete converters (Markdown, VizJson, ChartData) implement this
    interface, enabling polymorphic behavior and easy extension.
    
    The converter receives viz-json data from existing formatters and
    transforms it to the target output format.
    """
    
    @abstractmethod
    def convert(self, viz_json: Dict[str, Any]) -> Dict[str, Any]:
        """
        Convert viz-json data to the target output format.
        
        Args:
            viz_json: The viz-json data from existing formatters.
                     Expected structure:
                     {
                         "table": {
                             "type": "table",
                             "title": "...",
                             "data": {"headers": [...], "rows": [...]}
                         },
                         "chartHints": {...} or None
                     }
        
        Returns:
            Dict containing the converted output in the target format.
        """
        pass
    
    def _extract_table(self, viz_json: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """
        Extract table data from viz-json, handling both formats.
        
        Viz-json can have table data in two locations:
        1. viz_json["table"]["data"] - standard format
        2. viz_json["data"] - simplified format
        
        Args:
            viz_json: The viz-json data to extract table from.
        
        Returns:
            Dict with "headers" and "rows" keys, or None if no table found.
        """
        # Try standard format: {"table": {"data": {...}}}
        if "table" in viz_json:
            table = viz_json["table"]
            if isinstance(table, dict):
                if "data" in table:
                    return table["data"]
                # Table might directly contain headers/rows
                if "headers" in table and "rows" in table:
                    return {"headers": table["headers"], "rows": table["rows"]}
        
        # Try simplified format: {"data": {"headers": [...], "rows": [...]}}
        if "data" in viz_json:
            data = viz_json["data"]
            if isinstance(data, dict) and "headers" in data and "rows" in data:
                return data
            # Chart-shaped format: {"data": [{"time": ..., "open": ..., ...}, ...]}
            # emitted directly by chart formatters (historical bars, aggregates).
            if isinstance(data, list):
                return self._table_from_records(data)

        # Try direct format: {"headers": [...], "rows": [...]}
        if "headers" in viz_json and "rows" in viz_json:
            return {"headers": viz_json["headers"], "rows": viz_json["rows"]}

        return None

    # Preferred column order for record-list payloads (OHLCV bars); any other
    # keys are appended in first-seen order.
    _RECORD_KEY_ORDER = ("time", "open", "high", "low", "close", "volume", "vwap")

    def _table_from_records(self, records: list) -> Optional[Dict[str, Any]]:
        """
        Build {"headers", "rows"} from a list of flat record dicts.

        Args:
            records: List of dicts (e.g. OHLCV bars from chart formatters).

        Returns:
            Dict with "headers" and "rows" keys, or None if the list carries
            no dict records.
        """
        dict_records = [r for r in records if isinstance(r, dict)]
        if not dict_records:
            return None

        seen_keys: Dict[str, None] = {}
        for record in dict_records:
            for key in record:
                seen_keys.setdefault(key, None)

        headers = [k for k in self._RECORD_KEY_ORDER if k in seen_keys]
        headers += [k for k in seen_keys if k not in self._RECORD_KEY_ORDER]
        if not headers:
            return None

        rows = [[record.get(h, "") for h in headers] for record in dict_records]
        return {"headers": headers, "rows": rows}
    
    def _get_title(self, viz_json: Dict[str, Any]) -> str:
        """
        Extract title from viz-json data.
        
        Args:
            viz_json: The viz-json data to extract title from.
        
        Returns:
            The title string, or "Data" as default.
        """
        # Try standard format
        if "table" in viz_json and isinstance(viz_json["table"], dict):
            return viz_json["table"].get("title", "Data")
        
        # Try direct title
        return viz_json.get("title", "Data")
    
    def _get_chart_hints(self, viz_json: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """
        Extract chart hints from viz-json data.
        
        Args:
            viz_json: The viz-json data to extract chart hints from.
        
        Returns:
            The chartHints dict, or None if not present.
        """
        return viz_json.get("chartHints")
