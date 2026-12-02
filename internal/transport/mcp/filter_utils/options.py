"""Filter helpers for ``tools_options.py``.

The unified-snapshot payload that backs ``get_options_chain`` wraps contracts
in a ``results`` list with strike/volume living under various keys depending on
the upstream provider. :func:`apply_chain_filters` re-shapes the dict so the
generic :func:`apply_filters` works against the wrapped list, then puts it back.
"""

from typing import Any, Dict, Optional

from ..filters import apply_filters


__all__ = ["apply_chain_filters"]


def apply_chain_filters(
    data: Dict[str, Any],
    *,
    min_strike: Optional[float] = None,
    max_strike: Optional[float] = None,
    min_volume: Optional[int] = None,
    contract_type: Optional[str] = None,
) -> Dict[str, Any]:
    """Apply strike/volume/type bands to an options-chain snapshot payload.

    No-op if every band is ``None`` or if the payload isn't a dict carrying a
    ``results`` list (the formatter handles those shapes itself).

    In the unified-snapshot payload strike lives at ``details.strikePrice``
    and volume at ``session.volume`` — the dotted paths below MUST come first
    or the filter drops every row (it treats a missing field as no-match).
    """
    if min_strike is None and max_strike is None and min_volume is None and not contract_type:
        return data
    results = data.get("results") if isinstance(data, dict) else None
    if not isinstance(results, list):
        return data
    results = apply_filters(
        results,
        min_strike=min_strike,
        max_strike=max_strike,
        min_volume=min_volume,
        contract_type=contract_type,
        fields_override={
            "strike": ("details.strikePrice", "details.strike_price", "strikePrice", "strike"),
            "volume": ("session.volume", "day.volume", "volume", "v"),
            # deliberately excludes bare "type": on snapshot rows that's the
            # asset class ("options"), not the call/put leg type
            "contract_type": ("details.contractType", "details.contract_type", "contractType", "putCall"),
        },
    )
    return {**data, "results": results}
