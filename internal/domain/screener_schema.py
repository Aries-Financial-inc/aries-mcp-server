"""Dynamic tool description generator for the stock screener.

Builds a rich description string from the screener tag registry so the MCP
client LLM knows exactly which ``field`` values, operators, and query
structure to use when constructing screener requests.

Only a curated subset of ~60 common tags is embedded in the description to
keep token usage low.  The full ~700-tag catalog is available via the
companion ``list_screener_tags`` tool.
"""

from internal.data.screener_tags import get_tag_summary

_SCREENER_DESCRIPTION_TEMPLATE = """\
Screen and filter securities using the Intrinio Security Screener v2.

Build a query using ``operator``, ``clauses``, and optionally ``groups`` to \
express complex screening conditions with AND/OR/NOT logic.

## Query Structure

The query body has three parts:

- **operator** (required): Top-level logical operator — ``"AND"``, ``"OR"``, or ``"NOT"``
- **clauses** (required): Array of filter conditions at the top level
- **groups** (optional): Array of nested sub-groups, each with its own \
``operator``, ``clauses``, and optionally nested ``groups``

### Clause Format

Each clause is an object with:
- ``field``: The data tag name (see Available Tags below)
- ``operator``: Comparison operator — ``"eq"``, ``"gt"``, ``"gte"``, ``"lt"``, \
``"lte"``, ``"contains"``
- ``value``: The comparison value as a **string** (e.g. ``"1000000000"``, ``"0.15"``)

### Group Format

Each group is an object with:
- ``operator``: ``"AND"``, ``"OR"``, or ``"NOT"``
- ``clauses``: Array of clause objects
- ``groups`` (optional): Nested sub-groups

## Important Rules

- ONLY use ``field`` values from the Available Tags list below (or from \
``list_screener_tags``). Do NOT invent field names.
- String tags (marked ``[string]``) support only ``"eq"`` and ``"contains"`` \
operators. Example: ``sector``, ``industry_category``, ``name``, ``ticker``.
- **sector values** — valid sectors are: ``"Services"``, ``"Financial"``, \
``"Basic Materials"``, ``"Industrial Goods"``, ``"Conglomerates"``, \
``"Utilities"``, ``"Consumer Goods"``, ``"Healthcare"``, ``"Technology"``. \
Casing is ignored, and the sector names other tools use (``"TECHNOLOGY"``, \
``"FINANCE"``, ``"LIFESCIENCES"``, ``"TRADE&SERVICES"``) are mapped onto these \
automatically. Anything else (e.g. ``"Energy"``, ``"MANUFACTURING"``, \
``"REALESTATE&CONSTRUCTION"``) is rejected with a ValidationError that names \
the valid sectors — it never silently returns zero results. ``"Energy"`` and \
``"Real Estate"`` are ``industry_category`` values, not sectors.
- **industry_category values** — valid industries are: ``"Banking"``, \
``"Financial Services"``, ``"Retail"``, ``"Transportation"``, ``"Wholesale"``, \
``"Utilities"``, ``"Insurance"``, ``"Real Estate"``, ``"Chemicals"``, \
``"Computer Hardware"``, ``"Energy"``, ``"Metals & Mining"``, \
``"Electronics"``, ``"Materials & Construction"``, ``"Drugs"``, \
``"Automotive"``, ``"Internet"``, ``"Computer Software & Services"``, \
``"Manufacturing"``, ``"Telecommunications"``, ``"Health Services"``, \
``"Media"``. Values are case-sensitive and must match exactly.
- Numeric tags (marked ``[numeric]``) support ``"gt"``, ``"gte"``, ``"lt"``, \
``"lte"``, and ``"eq"``.
- Percentages and ratios are expressed as decimals: 25% = ``"0.25"``, \
20% = ``"0.20"``. Percentage values outside the decimal range (-1 to 1) are returned as \
written, with a note; the screener does not rescale them.
- A screen with zero matches says so in its title and notice; a zero result does not \
show which clause is too tight.
- Use ``"gte"`` / ``"lte"`` (NOT ``"gt"`` / ``"lt"``) when the user says \
"at least", "minimum", "X+", "X or more", or "no more than".
- All ``value`` fields MUST be **strings**, even for numbers \
(e.g. ``"1000000000"``, not ``1000000000``).

## Examples

### Example 1 — Simple numeric filter (no groups)

User: "Large-cap stocks with PE between 5 and 25"

```json
{{
  "operator": "AND",
  "clauses": [
    {{"field": "marketcap", "operator": "gte", "value": "1000000000"}},
    {{"field": "pricetoearnings", "operator": "gte", "value": "5"}},
    {{"field": "pricetoearnings", "operator": "lte", "value": "25"}}
  ]
}}
```

### Example 2 — Sector filter (string field)

User: "Financial sector stocks with market cap over 10B"

```json
{{
  "operator": "AND",
  "clauses": [
    {{"field": "sector", "operator": "eq", "value": "Financial"}},
    {{"field": "marketcap", "operator": "gte", "value": "10000000000"}}
  ]
}}
```

### Example 3 — Growth screening

User: "Stocks with at least 25% revenue growth and 20%+ EPS growth"

```json
{{
  "operator": "AND",
  "clauses": [
    {{"field": "revenuegrowth", "operator": "gte", "value": "0.25"}},
    {{"field": "epsgrowth", "operator": "gte", "value": "0.20"}}
  ]
}}
```

### Example 4 — With groups (OR / NOT logic)

User: "Find large cap stocks with PE under 15 or ROE above 20%"

```json
{{
  "operator": "AND",
  "clauses": [
    {{"field": "marketcap", "operator": "gt", "value": "10000000000"}}
  ],
  "groups": [
    {{
      "operator": "OR",
      "clauses": [
        {{"field": "pricetoearnings", "operator": "lt", "value": "15"}},
        {{"field": "roe", "operator": "gt", "value": "0.20"}}
      ]
    }}
  ]
}}
```

### Example 5 — NOT group

User: "Market cap over 1B, excluding stocks with PE > 5 and market cap > 2B"

```json
{{
  "operator": "AND",
  "clauses": [
    {{"field": "marketcap", "operator": "gt", "value": "1000000000"}}
  ],
  "groups": [
    {{
      "operator": "NOT",
      "clauses": [
        {{"field": "pricetoearnings", "operator": "gt", "value": "5"}},
        {{"field": "marketcap", "operator": "gt", "value": "2000000000"}}
      ]
    }}
  ]
}}
```

## Available Tags
{tag_summary}

DATA HANDLING GUIDANCE:
1. Preserve source values and units; never invent missing observations.
2. Summarize and analyze the evidence to answer the user's request. Label derived \
calculations separately and identify their inputs and assumptions.
3. Respect timestamps, missing fields, pagination, and truncation; do not \
describe partial or stale evidence as complete or current.
4. Use the returned table when displaying the source data; avoid duplicating \
it unless the user requests a different presentation.
5. If user requests a chart, use chartHints to determine compatible types \
and construct chart viz-json from table data
"""


def build_screener_tool_description() -> str:
    """Return the full tool description with all available tags embedded."""
    tag_summary = get_tag_summary()
    return _SCREENER_DESCRIPTION_TEMPLATE.format(tag_summary=tag_summary)
