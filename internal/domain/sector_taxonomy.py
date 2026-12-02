"""Sector names for the screener and the equity tools.

The screener (Intrinio) uses nine sector names. The equity tools
(Finance.dev) use the eight names in ``EQUITY_SECTORS``. This module holds
both lists so no other module keeps its own copy.
"""

from typing import Dict, Optional

# Intrinio's sector vocabulary. Every other tool in this fleet (and the REST
# spec's sector enum) speaks the Finance.dev/SEC vocabulary, which the screener
# matches to zero rows with no error (F-047). Canonicalise here, and reject
# what cannot be mapped instead of returning an empty result.
SCREENER_SECTORS = (
    "Services", "Financial", "Basic Materials", "Industrial Goods",
    "Conglomerates", "Utilities", "Consumer Goods", "Healthcare", "Technology",
)

# GICS-style and Finance.dev names a model may carry over to the screener.
SCREENER_SECTOR_ALIASES = {
    "FINANCE": "Financial",
    "LIFESCIENCES": "Healthcare",
    "TRADE&SERVICES": "Services",
    "FINANCIALS": "Financial",
    "FINANCIAL SERVICES": "Financial",
    "HEALTH CARE": "Healthcare",
    "INFORMATION TECHNOLOGY": "Technology",
    "MATERIALS": "Basic Materials",
    "INDUSTRIALS": "Industrial Goods",
}

# Default until the sector probe answers (15 section 6.1). This is the list the
# model is told today (registry, tool_description_registry.py).
EQUITY_SECTORS = (
    "ENERGY&TRANSPORTATION", "FINANCE", "INDUSTRIALAPPLICATIONSANDSERVICES",
    "LIFESCIENCES", "MANUFACTURING", "REALESTATE&CONSTRUCTION", "TECHNOLOGY",
    "TRADE&SERVICES",
)

# Clear pairs only: an equity sector maps to a screener sector only when the
# two names describe the same group. Everything else maps to nothing.
EQUITY_TO_SCREENER = {
    "TECHNOLOGY": "Technology",
    "LIFESCIENCES": "Healthcare",
    "FINANCE": "Financial",
    "TRADE&SERVICES": "Services",
}

_SCREENER_LOOKUP = {
    **{s.upper(): s for s in SCREENER_SECTORS},
    **SCREENER_SECTOR_ALIASES,
}


def _squash(value: object) -> str:
    """Trim, collapse inner spaces, turn underscores into spaces, upper-case."""
    return " ".join(str(value).replace("_", " ").split()).upper()


def canonical_screener_sector(value: object) -> Optional[str]:
    """Map any casing or known alias of a screener sector onto its name, or None."""
    return _SCREENER_LOOKUP.get(_squash(value))


def canonical_equity_sector(value: object) -> Optional[str]:
    """Return the upper-case equity sector name, or None if it is not listed."""
    key = _squash(value)
    return key if key in EQUITY_SECTORS else None


# Upstream labels that name the same group, mapped to one label. Empty until the
# owner-approved pairs are confirmed (plan 41/26 M2), so every label maps to itself
# after trimming and upper-casing.
CANONICAL_SECTOR_LABELS: Dict[str, str] = {}


def canonical_label(value: object) -> str:
    """One label per sector for movers and sector-wise output. None becomes ''."""
    if value is None:
        return ""
    key = _squash(value)
    return CANONICAL_SECTOR_LABELS.get(key, key)
