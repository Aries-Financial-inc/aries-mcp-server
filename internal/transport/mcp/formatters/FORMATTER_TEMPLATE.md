# Formatter Template Guide

This document provides a standardized template for creating and updating MCP tool formatters.

## Template Code

```python
"""Viz-JSON formatters for [domain] tools.

This module provides formatters for [describe tools].
"""

import json
from typing import Any, Dict, List, Optional

from internal.transport.mcp.formatters.chart_hints import (
    DataCategory,
    with_chart_hints,
)


def format_[tool_name](data: Any) -> Dict[str, Any]:
    """
    Format [tool_name] response to viz-json table format.
    
    Args:
        data: API response (list or dict with data/items/events field)
    
    Returns:
        Dict with 'table' and 'chartHints' keys
    """
    # ==========================================================================
    # STEP 1: Extract main data array and metadata
    # ==========================================================================
    items: List[Dict[str, Any]] = []
    metadata: Dict[str, Any] = {}
    
    if isinstance(data, list):
        items = data
    elif isinstance(data, dict):
        # Try common data keys in order of precedence
        for key in ["events", "data", "items", "results", "records"]:
            if key in data:
                items = data[key]
                break
        # Capture metadata (non-data fields like pagination, importantDates, etc.)
        data_keys = {"events", "data", "items", "results", "records"}
        metadata = {k: v for k, v in data.items() if k not in data_keys}
        # Handle single item wrapped in dict
        if isinstance(items, dict):
            items = [items]
    
    # ==========================================================================
    # STEP 2: Handle empty data case
    # ==========================================================================
    if not items:
        table = {
            "type": "table",
            "title": "[Tool Name]",
            "data": {
                "headers": ["Message"],
                "rows": [["No data available"]]
            }
        }
        return with_chart_hints(table, DataCategory.KEY_VALUE)
    
    # ==========================================================================
    # STEP 3: Define preferred columns (in display order)
    # ==========================================================================
    # List the most useful fields first, in logical order
    # Example: date, time, name/symbol, category, values, source
    preferred_columns = [
        "date",
        "symbol",
        "name",
        # ... add more fields in display order
    ]
    
    # ==========================================================================
    # STEP 4: Define excluded fields (internal/redundant)
    # ==========================================================================
    # Fields to hide from users (internal IDs, URLs, timestamps, etc.)
    excluded_fields = {
        "id",
        "internalId",
        "lastUpdate",
        "sourceUrl",
        # ... add more fields to exclude
    }
    
    # ==========================================================================
    # STEP 5: Build headers from preferred columns + remaining fields
    # ==========================================================================
    if isinstance(items[0], dict):
        available_keys = set(items[0].keys())
        
        # Start with preferred columns that exist in data
        headers = [col for col in preferred_columns if col in available_keys]
        
        # Add remaining columns (not preferred, not excluded)
        for key in items[0].keys():
            if key not in headers and key not in excluded_fields:
                headers.append(key)
    else:
        headers = ["Value"]
    
    # ==========================================================================
    # STEP 6: Build rows with value transformations
    # ==========================================================================
    rows = []
    for item in items:
        if not isinstance(item, dict):
            rows.append([str(item)])
            continue
        
        row = []
        for header in headers:
            value = item.get(header, "")
            
            # Transform values based on type
            if value is None:
                row.append("")
            elif isinstance(value, bool):
                row.append("Yes" if value else "No")
            elif isinstance(value, (list, dict)):
                try:
                    row.append(json.dumps(value))
                except (TypeError, ValueError):
                    row.append(str(value))
            else:
                # Apply custom transformations here
                # Example: format dates, map codes to labels, etc.
                row.append(str(value))
        
        rows.append(row)
    
    # ==========================================================================
    # STEP 7: Build table viz-json
    # ==========================================================================
    table = {
        "type": "table",
        "title": f"[Tool Name] ({len(items)} items)",
        "data": {
            "headers": headers,
            "rows": rows
        }
    }
    
    # ==========================================================================
    # STEP 8: Return with appropriate chart hints
    # ==========================================================================
    # Choose DataCategory based on data nature:
    # - KEY_VALUE: Profile data, text-heavy tables (chartHints = None)
    # - TIME_SERIES: Historical data with dates (line, area charts)
    # - DISTRIBUTION: Sector exposure, allocations (pie, donut, barChart)
    # - COMPARISON: Rankings, ratings, vs estimates (barChart, groupedBar)
    # - OHLCV: Price bars with OHLC data (candlestick, line)
    # - METRICS: Single scores/gauges (radialBar)
    
    result = with_chart_hints(table, DataCategory.KEY_VALUE)
    
    # Add metadata if present (e.g., importantDates, pagination)
    if metadata:
        # Option 1: Add specific fields
        # if "importantDates" in metadata:
        #     result["importantDates"] = metadata["importantDates"]
        
        # Option 2: Add all metadata
        result["metadata"] = metadata
    
    return result
```

## Common Value Transformations

### Format Importance Levels
```python
def _format_importance(importance: int) -> str:
    """Convert importance level to readable format."""
    if importance == 3:
        return "High"
    elif importance == 2:
        return "Medium"
    elif importance == 1:
        return "Low"
    return str(importance) if importance else ""
```

### Format Time (Remove Seconds)
```python
# Format time (remove seconds if present)
time_str = event.get("time", "")
if time_str and len(time_str) > 5:
    time_str = time_str[:5]  # "13:30:00" -> "13:30"
```

### Format Large Numbers
```python
def _format_large_number(value: float) -> str:
    """Format large numbers with B/M/K suffixes."""
    if value is None:
        return ""
    if abs(value) >= 1_000_000_000:
        return f"${value / 1_000_000_000:.2f}B"
    elif abs(value) >= 1_000_000:
        return f"${value / 1_000_000:.2f}M"
    elif abs(value) >= 1_000:
        return f"${value / 1_000:.2f}K"
    return f"${value:.2f}"
```

### Format Timestamps
```python
from datetime import datetime

# Unix timestamp to date
updated = item.get("updated")
if updated:
    updated_str = datetime.fromtimestamp(updated).strftime("%Y-%m-%d")
else:
    updated_str = ""
```

### Format Percentages
```python
# Format percentage with sign
change = item.get("change", 0)
change_str = f"{change:+.2f}%" if change else ""
```

## DataCategory Selection Guide

| Category | Use Case | Example Tools |
|----------|----------|---------------|
| `KEY_VALUE` | Profile data, text-heavy tables | company_profile, bull_bear_signals |
| `TIME_SERIES` | Historical data with dates | historical_bars, economic_indicators |
| `DISTRIBUTION` | Sector exposure, allocations | etf_sector_exposure, revenue_breakdown |
| `COMPARISON` | Rankings, ratings, comparisons | top_gainers, analyst_ratings |
| `OHLCV` | Price bars with OHLC data | stock_aggregates, indices_bars |
| `METRICS` | Single scores/gauges | sentiment_score |

## Checklist

Before submitting a formatter update:

- [ ] Extracted data array from correct key (events/data/items/results)
- [ ] Captured metadata fields (importantDates, pagination, etc.)
- [ ] Defined preferred columns in logical order
- [ ] Excluded internal/redundant fields
- [ ] Applied value transformations (None, bool, lists, timestamps)
- [ ] Used `with_chart_hints()` for consistency
- [ ] Selected appropriate DataCategory
- [ ] Added metadata to result if present
- [ ] Tested with actual API response
