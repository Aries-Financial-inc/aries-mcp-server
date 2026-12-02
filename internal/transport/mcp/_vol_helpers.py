"""Shared helpers for volatility surface and IV smile tools.

Extracted from tools_options.py to reduce duplication between
get_volatility_surface and get_iv_smile.
"""

import asyncio
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from .tools_common import api_request

# Min IV percentage — below is stale/bad data
IV_FLOOR = 5.0


async def fetch_spot_and_expiries(
    symbol: str,
) -> Tuple[Optional[float], List[str], Optional[Dict[str, Any]]]:
    """Fetch spot price and expiry dates in parallel.

    Returns:
        (spot_price, expiry_dates, error_dict)
        If error_dict is not None, the caller should return it immediately.
    """
    quote_resp, expiry_resp = await asyncio.gather(
        api_request("GET", "/v1/chart/quotes", params={"symbols": symbol}),
        api_request("GET", f"/v1/options/{symbol}/expiry-dates"),
    )
    quote_resp.raise_for_status()
    expiry_resp.raise_for_status()

    # Extract spot price
    quote_data = quote_resp.json()
    spot_price = None
    d_list = quote_data.get("d", [])
    if d_list and isinstance(d_list, list):
        v = d_list[0].get("v", {})
        lp = v.get("lp")
        if lp is not None:
            spot_price = float(lp)

    if spot_price is None:
        return None, [], {"error": "NoSpotPrice", "message": f"Could not fetch spot price for {symbol}"}

    all_expiries = expiry_resp.json().get("expiryDates", [])
    return spot_price, all_expiries, None


def extract_iv_from_contracts(
    contracts: List[Dict[str, Any]],
    iv_floor: float = IV_FLOOR,
) -> Tuple[Dict[float, float], Dict[float, float], int, int]:
    """Parse raw contracts into per-strike call/put IV dicts.

    For each strike, keeps the highest IV seen (dedup for multiple contracts
    at the same strike).

    Returns:
        (call_iv, put_iv, total_contracts, total_with_iv)
    """
    call_iv: Dict[float, float] = {}
    put_iv: Dict[float, float] = {}
    total_contracts = 0
    total_with_iv = 0

    for item in contracts:
        if not isinstance(item, dict):
            continue
        details = item.get("details", {}) or {}
        strike = details.get("strikePrice")
        if strike is None:
            continue
        strike = float(strike)
        total_contracts += 1

        iv = item.get("impliedVolatility")
        if iv is None:
            continue
        iv_pct = round(iv * 100, 2)
        if iv_pct < iv_floor:
            continue
        total_with_iv += 1

        ct = (details.get("contractType") or "").lower()
        if ct == "call":
            if strike not in call_iv or iv_pct > call_iv[strike]:
                call_iv[strike] = iv_pct
        elif ct == "put":
            if strike not in put_iv or iv_pct > put_iv[strike]:
                put_iv[strike] = iv_pct

    return call_iv, put_iv, total_contracts, total_with_iv


def merge_call_put_iv(
    call_iv: Dict[float, float],
    put_iv: Dict[float, float],
    strikes: List[float],
) -> List[Optional[float]]:
    """Merge call and put IV into a combined list.

    Average where both exist, otherwise use whichever is available.
    """
    combined: List[Optional[float]] = []
    for s in strikes:
        c = call_iv.get(s)
        p = put_iv.get(s)
        if c is not None and p is not None:
            combined.append(round((c + p) / 2, 2))
        elif c is not None:
            combined.append(c)
        elif p is not None:
            combined.append(p)
        else:
            combined.append(None)
    return combined


def clean_iv_row(
    row: List[Optional[float]],
    remove_outliers_fn,
    interpolate_fn,
) -> List[Optional[float]]:
    """Apply outlier removal and interpolation to an IV row."""
    return interpolate_fn(remove_outliers_fn(row))
