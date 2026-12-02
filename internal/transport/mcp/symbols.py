"""Symbol-format helpers shared across MCP tools.

Options data endpoints speak Polygon-style tickers ("O:SPY260731C00734000")
while order endpoints want the bare OCC symbol ("SPY260731C00734000"). These
helpers translate between the two so chain output can feed straight into
order tools.
"""

import re
from typing import Optional


__all__ = ["is_occ_option_symbol", "normalize_occ_symbol", "strike_from_occ_symbol"]

# OSI/OCC option symbol, e.g. "AAPL  260821C00300000" or "SPY260731C00734000".
# Adjusted/non-standard contracts carry a digit suffix in the root (AAPL1);
# the optional digit before the date keeps those recognized as complete symbols.
_OCC_OPTION_SYMBOL = re.compile(r"^[A-Z]{1,6}\d?\s*\d{6}[CP]\d{8}$")


def normalize_occ_symbol(symbol: str) -> str:
    """Strip the Polygon ``O:`` prefix (and surrounding whitespace) from a symbol.

    Order endpoints reject prefixed tickers with "Quote Unavailable"; data
    tools return them prefixed. Equity symbols pass through unchanged.
    """
    s = (symbol or "").strip()
    if s[:2].upper() == "O:":
        s = s[2:]
    return s


def is_occ_option_symbol(symbol: str) -> bool:
    """Report whether ``symbol`` is an OCC option symbol (``O:`` prefix allowed).

    Such a symbol already encodes expiry, strike and put/call, so an order leg
    carrying one needs no separate maturity/strikePrice/putCall fields.
    """
    return bool(_OCC_OPTION_SYMBOL.match(normalize_occ_symbol(symbol).upper()))


def strike_from_occ_symbol(symbol: str) -> Optional[float]:
    """Parse the strike price out of an OCC option symbol.

    OCC encodes the strike in the final 8 digits as price × 1000
    (e.g. ``SPY260731C00734000`` → 734.0). Returns None when the tail
    isn't a plausible OCC strike.
    """
    s = normalize_occ_symbol(symbol)
    if len(s) < 9:
        return None
    tail = s[-8:]
    if not tail.isdigit():
        return None
    return int(tail) / 1000.0
