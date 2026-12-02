"""Screener tags registry.

Loads Intrinio screener data tags from JSON files organized by category.
Tags are loaded once at import time and cached in module-level variables.

Only a curated subset of the most common tags is embedded in the
``screen_stocks`` tool description to save tokens.  The full catalog is
available via ``get_full_tag_summary()`` / ``get_all_tags()`` and exposed
to the LLM through the ``list_screener_tags`` tool.
"""

import json
from pathlib import Path
from typing import Dict, List, Optional, Set

from internal.infra.observability.logger import get_fallback_logger

logger = get_fallback_logger(__name__)

_TAGS_DIR = Path(__file__).parent

_CATEGORY_FILES: Dict[str, str] = {
    "Calculations & Metrics": "calculations_metrics.json",
    "Basic Info": "basic_info.json",
    "Stock Price Data": "stock_price_data.json",
    "Income Statement": "income_statement.json",
    "Balance Sheet": "balance_sheet.json",
    "Cash Flow": "cash_flow.json",
    "Dividend Data": "dividend_data.json",
    "Earnings Calendar": "earnings_calendar.json",
    "Analyst Estimates": "analyst_estimates.json",
    "Analyst Ratings": "analyst_ratings.json",
    "TipRanks Data": "tipranks_data.json",
}

_AUXILIARY_FILES: Dict[str, str] = {
    "stock_exchanges_by_id": "stock_exchanges_by_id.json",
}

CURATED_TAGS: Set[str] = {
    # Valuation
    "marketcap", "pricetoearnings", "pricetobook", "pricetorevenue",
    "pricetotangiblebook", "enterprisevalue", "evtoebitda", "evtoebit",
    "evtorevenue", "earningsyield", "dividendyield",
    # Forecasted Valuation
    "pricetocurrentyearearnings",
    # Profitability
    "roe", "roa", "roic", "roce", "grossmargin", "operatingmargin",
    "profitmargin", "ebitdamargin",
    # Metrics
    "ebitda", "ebit", "freecashflow", "bookvaluepershare", "debt", "capex",
    # Solvency / Leverage / Liquidity
    "debttoequity", "debttototalcapital", "currentratio", "quickratio",
    "altmanzscore",
    # Growth
    "epsgrowth", "revenuegrowth", "netincomegrowth", "ebitdagrowth",
    # Income Statement
    "totalrevenue", "netincome", "dilutedeps", "basiceps", "totalgrossprofit",
    # Balance Sheet
    "totalassets", "totalliabilities", "totalequity", "cashandequivalents",
    "longtermdebt",
    # Price Data
    "close_price", "volume", "beta", "52_week_high", "52_week_low",
    # Basic Info
    "sector", "industry_category", "name", "ticker", "employees",
    # Cash Flow
    "netcashfromoperatingactivities",
    # Earnings Calendar
    "next_earnings_date",
    # Analyst Ratings
    "zacks_analyst_rating_mean", "zacks_target_price_mean",
}

# Loaded at module init
_tags_by_category: Dict[str, List[dict]] = {}
_all_tags: List[dict] = []
_stock_exchanges_by_id: Dict[str, dict] = {}


def _load_tags() -> None:
    """Load all tag JSON files into module-level caches."""
    global _tags_by_category, _all_tags, _stock_exchanges_by_id
    for category, filename in _CATEGORY_FILES.items():
        filepath = _TAGS_DIR / filename
        if filepath.exists():
            with open(filepath) as f:
                tags = json.load(f)
            _tags_by_category[category] = tags
            _all_tags.extend(tags)
        else:
            logger.warning("Screener tag file missing: %s", str(filepath))

    stock_exchanges_file = _TAGS_DIR / _AUXILIARY_FILES["stock_exchanges_by_id"]
    if stock_exchanges_file.exists():
        with open(stock_exchanges_file) as f:
            payload = json.load(f)
        if isinstance(payload, dict):
            _stock_exchanges_by_id = payload
        else:
            logger.warning(
                "Auxiliary screener file %s must contain a JSON object",
                stock_exchanges_file,
            )
    else:
        logger.warning("Auxiliary screener file missing: %s", stock_exchanges_file)


def get_all_tags() -> List[dict]:
    """Return all tags across all categories."""
    return _all_tags


def get_tags_by_category(category: str) -> List[dict]:
    """Return tags for a specific category."""
    return _tags_by_category.get(category, [])


def get_categories() -> Dict[str, List[dict]]:
    """Return the full category -> tags mapping."""
    return _tags_by_category


def get_category_names() -> List[str]:
    """Return available category names."""
    return list(_tags_by_category.keys())


def get_category_counts() -> str:
    """Category names and tag counts, for list_screener_tags with no category (plan 41, 25 M4)."""
    lines = [f"- {cat}: {len(tags)} tags" for cat, tags in _tags_by_category.items() if tags]
    return "Screener tag categories (pass category to list its tags):\n" + "\n".join(lines)


def get_tag_summary() -> str:
    """Build a *curated* tag summary for embedding in tool descriptions.

    Only includes tags in ``CURATED_TAGS`` to keep the tool description
    small (~1,000 tokens instead of ~5,500).  Appends a note directing
    the LLM to the ``list_screener_tags`` tool for the full catalog.
    """
    lines: list[str] = []
    for category, tags in _tags_by_category.items():
        curated = [t for t in tags if t["tag"] in CURATED_TAGS]
        if not curated:
            continue
        lines.append(f"\n### {category}")
        for t in curated:
            units = t.get("units", "")
            units_str = f", {units}" if units else ""
            is_string = units.lower() == "string" if units else False
            if is_string:
                type_label = "[string -- use eq/contains only]"
            else:
                type_label = "[numeric]"
            lines.append(
                f"- {t['tag']} ({t['name']}{units_str}) {type_label}"
            )
    total = len(_all_tags)
    lines.append(
        f"\n> These are the most common tags ({len(CURATED_TAGS)} of {total}). "
        "For the full catalog, call the **list_screener_tags** tool."
    )
    return "\n".join(lines)


def get_full_tag_summary(category: Optional[str] = None) -> str:
    """Build a complete tag summary with all tags, optionally filtered.

    Used by the ``list_screener_tags`` tool to return the full catalog
    on demand (only when the LLM explicitly asks for it).
    """
    lines: list[str] = []
    categories = _tags_by_category
    if category:
        matched = {k: v for k, v in categories.items() if k.lower() == category.lower()}
        if not matched:
            return f"Unknown category '{category}'. Valid: {', '.join(categories.keys())}"
        categories = matched

    for cat, tags in categories.items():
        if not tags:
            continue
        lines.append(f"\n### {cat}")
        for t in tags:
            units = t.get("units", "")
            units_str = f", {units}" if units else ""
            desc = t.get("description", "")
            if desc:
                lines.append(f"- {t['tag']} ({t['name']}{units_str}) — {desc}")
            else:
                lines.append(f"- {t['tag']} ({t['name']}{units_str})")
    return "\n".join(lines)


def get_stock_exchanges_by_id() -> Dict[str, dict]:
    """Return stock exchanges keyed by Intrinio exchange id."""
    return _stock_exchanges_by_id


# Load on import
_load_tags()
