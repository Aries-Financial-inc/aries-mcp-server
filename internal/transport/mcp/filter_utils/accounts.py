"""Filter helpers for ``tools_accounts.py``.

Schema-aware bits that the generic :func:`apply_filters` can't express:
- ``is_sim`` is a bool flag (no generic boolean filter in the base library).
- Position ``side`` is derived from the *sign* of ``quantity``, not an explicit
  field, so it can't be done by ``filter_by_side`` alone.
- Order notional has to be reconstructed from ``cumQty × avgPrice`` (with a
  ``qty × price`` fallback) — there's no single field to range-filter.

The public entry point for orders is :func:`apply_order_filters` which composes
the generic filters with the value filter above.
"""

from typing import Any, Dict, List, Optional

from ..filters import apply_filters, _as_float


__all__ = [
    "filter_by_is_sim",
    "filter_positions_by_side",
    "filter_position_value",
    "contract_multiplier",
    "order_notional",
    "filter_orders_by_value",
    "apply_order_filters",
]


# ordStatus values that mean the order is still working. Callers asking for
# "OPEN" mean the group, not the literal ordStatus — a just-placed order sits
# in NEW until the venue acks it, and pollers must not miss it.
_OPEN_STATUS_ALIASES = ("OPEN", "NEW", "PENDING_NEW", "PARTIALLY_FILLED", "REPLACED")


def _expand_status_aliases(status: Optional[str]) -> Optional[str]:
    """Expand group tokens (``OPEN``) in a CSV status filter to raw ordStatus values."""
    if not status:
        return status
    tokens: List[str] = []
    for tok in str(status).split(","):
        t = tok.strip().upper()
        if not t:
            continue
        if t == "OPEN":
            tokens.extend(_OPEN_STATUS_ALIASES)
        else:
            tokens.append(t)
    return ",".join(dict.fromkeys(tokens)) if tokens else status


def filter_by_is_sim(
    accounts: List[Dict[str, Any]],
    is_sim: Optional[bool],
) -> List[Dict[str, Any]]:
    """Keep only accounts whose ``is_sim`` flag matches the requested bool."""
    if is_sim is None:
        return accounts
    target = bool(is_sim)
    return [a for a in accounts if bool(a.get("is_sim", False)) is target]


def filter_positions_by_side(
    positions: List[Dict[str, Any]],
    side: Optional[str],
) -> List[Dict[str, Any]]:
    """Filter positions by LONG / SHORT (derived from ``quantity`` sign)."""
    if not side:
        return positions
    want = side.strip().upper()
    if want not in {"LONG", "SHORT"}:
        return positions
    out: List[Dict[str, Any]] = []
    for p in positions:
        q = _as_float(p.get("quantity"))
        if q is None or q == 0:
            continue
        if want == "LONG" and q > 0:
            out.append(p)
        elif want == "SHORT" and q < 0:
            out.append(p)
    return out


def filter_position_value(
    positions: List[Dict[str, Any]],
    *,
    min_value: Optional[float],
    max_value: Optional[float],
    symbol_contains: Optional[str],
    sort_by: Optional[str],
    sort_order: Optional[str],
) -> List[Dict[str, Any]]:
    """Run symbol/value/sort filters with the position field overrides baked in."""
    return apply_filters(
        positions,
        symbol_contains=symbol_contains,
        min_value=min_value,
        max_value=max_value,
        sort_by=sort_by,
        sort_order=sort_order,
        fields_override={"value": ("marketValue",)},
    )


def contract_multiplier(o: Dict[str, Any]) -> float:
    """Per-contract deliverable multiplier for order notional math.

    Option prices are quoted per share while quantities are in contracts, so
    notionals need ``× contract size``. Prefer an explicit contractSize /
    multiplier from a leg; fall back to the standard 100 for OPTION orders
    (hardcoding 100 alone breaks adjusted/mini contracts); equities are 1.
    """
    legs = o.get("legs") or []
    is_option = str(o.get("instrument", "")).upper() == "OPTION"
    for leg in legs:
        if not isinstance(leg, dict):
            continue
        for key in ("contractSize", "multiplier"):
            size = _as_float(leg.get(key))
            if size and size > 0:
                return size
        if str(leg.get("securityType", "")).upper() in {"OPTION", "OPT"}:
            is_option = True
    return 100.0 if is_option else 1.0


def order_notional(o: Dict[str, Any]) -> Optional[float]:
    """Best-effort notional of an order: ``cumQty × avgPrice``, fallback ``qty × price``.

    Both branches include the contract multiplier so option orders (per-share
    prices, per-contract quantities) aren't undervalued 100×.
    """
    mult = contract_multiplier(o)
    cum = _as_float(o.get("cumQty"))
    avg = _as_float(o.get("avgPrice"))
    if cum and avg:
        return cum * avg * mult
    qty = _as_float(o.get("qty"))
    price = _as_float(o.get("price"))
    if qty and price:
        return qty * price * mult
    return None


def filter_orders_by_value(
    orders: List[Dict[str, Any]],
    min_value: Optional[float],
    max_value: Optional[float],
) -> List[Dict[str, Any]]:
    """Filter orders by notional range using :func:`order_notional`."""
    if min_value is None and max_value is None:
        return orders
    out: List[Dict[str, Any]] = []
    for o in orders:
        v = order_notional(o)
        if v is None:
            continue
        if min_value is not None and v < min_value:
            continue
        if max_value is not None and v > max_value:
            continue
        out.append(o)
    return out


def apply_order_filters(
    orders: List[Dict[str, Any]],
    *,
    status: Optional[str] = None,
    side: Optional[str] = None,
    order_type: Optional[str] = None,
    symbol_contains: Optional[str] = None,
    min_value: Optional[float] = None,
    max_value: Optional[float] = None,
) -> List[Dict[str, Any]]:
    """Apply the standard order-filter set against the v2 ``Order`` schema.

    The v2 payload calls status ``ordStatus``; this is mapped via
    ``fields_override`` so callers can keep using the generic ``status`` kwarg.
    ``OPEN`` is expanded to the full still-working group (NEW, PENDING_NEW,
    OPEN, PARTIALLY_FILLED, REPLACED) so pollers don't miss unacked orders.
    """
    orders = apply_filters(
        orders,
        status=_expand_status_aliases(status),
        side=side,
        order_type=order_type,
        symbol_contains=symbol_contains,
        fields_override={"status": ("ordStatus", "status", "state")},
    )
    orders = filter_orders_by_value(orders, min_value, max_value)
    return orders
