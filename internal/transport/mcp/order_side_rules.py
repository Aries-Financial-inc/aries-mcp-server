"""Position-aware side and quantity rules for stock orders.

A port of the web app's order-ticket rules (aries-web-app src/utils/order.ts:
stockSidesForPosition, getQtyCapacity, getSideErrorMessage) so an order the
assistant places is held to the same limits as one placed by hand:

- shorting off: BUY unlimited, SELL up to the long position.
- shorting on, flat: BUY or SELL_SHORT, both unlimited.
- shorting on, long: BUY unlimited, SELL up to the position.
- shorting on, short: SELL_SHORT unlimited, BUY_TO_COVER up to the short.

Like the web app, only stock orders are capped (option orders are not), open
orders do not reduce the capacity, and the position is the account's
``quantity`` for the symbol (negative = short, missing = 0). The short-selling
flag comes from the account detail API (see tools_common.get_short_selling_enabled).
"""

import math
from typing import Any, Optional, Sequence, Tuple

from internal.infra.finance_api.http_context import (
    clear_http_metadata,
    get_http_metadata,
    set_http_metadata,
)

from .symbols import is_occ_option_symbol, normalize_occ_symbol
from .tools_accounts import _get_account_positions_impl
from .tools_common import ShortSellingUnknown, get_short_selling_enabled

# The web app rounds quantities to 5 dp (QUANTITY_DECIMAL_PLACES), so a
# fractional close can land a hair above the holding. Allow that last digit.
_QTY_TOLERANCE = 1e-5

_READABLE_SIDE = {
    "BUY": "buy",
    "SELL": "sell",
    "BUY_TO_COVER": "cover",
    "SELL_SHORT": "short",
}


def stock_sides_for_position(short_selling_enabled: bool, position_qty: float) -> Tuple[str, ...]:
    """The two sides a stock order may take against ``position_qty``."""
    if not short_selling_enabled:
        return ("BUY", "SELL")
    if position_qty == 0:
        return ("BUY", "SELL_SHORT")
    if position_qty > 0:
        return ("BUY", "SELL")
    return ("BUY_TO_COVER", "SELL_SHORT")


def qty_capacity(short_selling_enabled: bool, position_qty: float, side: str) -> float:
    """Most shares ``side`` may trade against ``position_qty``; 0 when the side is not allowed."""
    if not short_selling_enabled:
        capacity = {"SELL": position_qty if position_qty > 0 else 0, "BUY": math.inf}
    elif position_qty == 0:
        capacity = {"SELL_SHORT": math.inf, "BUY": math.inf}
    elif position_qty > 0:
        capacity = {"SELL": position_qty, "BUY": math.inf}
    else:
        capacity = {"SELL_SHORT": math.inf, "BUY_TO_COVER": abs(position_qty)}
    return capacity.get(side, 0)


def _format_qty(qty: float) -> str:
    return f"{qty:.5f}".rstrip("0").rstrip(".")


PERMISSION_UNKNOWN_MESSAGE = (
    "Couldn't check whether this account can sell short, so the order was not sent. Try again."
)


def _refusal(
    short_selling_enabled: bool,
    position_qty: float,
    symbol: str,
    side: str,
    qty: float,
) -> Optional[Tuple[str, str]]:
    """(reason, allowed sides) when ``side``/``qty`` is not allowed, else None."""
    capacity = qty_capacity(short_selling_enabled, position_qty, side)
    tolerance = _QTY_TOLERANCE if capacity > 0 else 0
    if qty <= capacity + tolerance:
        return None
    more = f" more than {_format_qty(capacity)}" if capacity > 0 else ""
    allowed = " or ".join(stock_sides_for_position(short_selling_enabled, position_qty))
    return (
        f"Can't {_READABLE_SIDE.get(side, side.lower())} {symbol.upper()}{more}.",
        f"Sides allowed for this position: {allowed}.",
    )


def stock_order_error(
    short_selling_enabled: bool,
    position_qty: float,
    symbol: str,
    side: str,
    qty: float,
) -> Optional[str]:
    """The reason ``side``/``qty`` is not allowed against ``position_qty``, or None."""
    refusal = _refusal(short_selling_enabled, position_qty, symbol, side, qty)
    return " ".join(refusal) if refusal else None


def stock_order_error_without_permission(
    position_qty: float,
    symbol: str,
    side: str,
    qty: float,
) -> Optional[str]:
    """``stock_order_error`` for when the short-selling permission could not be read.

    Many orders get the same verdict with shorting on or off: a BUY against a
    long or flat position, a SELL within a long position. The position alone
    decides those. Raises RuntimeError when the verdict depends on the
    permission, so an unverified order is never sent.
    """
    off = _refusal(False, position_qty, symbol, side, qty)
    on = _refusal(True, position_qty, symbol, side, qty)
    if off is None and on is None:
        return None
    if off is None or on is None or off[0] != on[0]:
        raise RuntimeError(PERMISSION_UNKNOWN_MESSAGE)
    # Refused either way. Name the allowed sides only if they don't depend on the permission.
    return " ".join(off) if off == on else off[0]


def is_stock_order(symbol: str, legs: Optional[Sequence[Any]] = None) -> bool:
    """True for a plain equity order (no option legs, not an OCC option symbol)."""
    return not legs and not is_occ_option_symbol(normalize_occ_symbol(symbol))


def needs_position(short_selling_enabled: bool, side: str) -> bool:
    """Whether the verdict for ``side`` depends on the position at all."""
    return short_selling_enabled or side == "SELL"


async def get_position_qty(account_id: str, symbol: str) -> float:
    """The account's position quantity in ``symbol``; 0 when it holds none."""
    try:
        positions = await _get_account_positions_impl(account_id)
    except Exception as exc:
        raise RuntimeError(
            f"Couldn't check the {symbol.upper()} position, so the order was not sent. Try again."
        ) from exc
    for position in positions:
        if str(position.get("symbol", "")).upper() == symbol.upper():
            return float(position.get("quantity") or 0)
    return 0.0


async def check_stock_order(
    account_id: str,
    symbol: str,
    side: str,
    qty: str,
    legs: Optional[Sequence[Any]] = None,
) -> None:
    """Raise ValueError when a stock order breaks the side/quantity rules.

    Option orders pass through without any account call. For a stock order the
    short-selling permission is read from the account detail API. When it
    cannot be read, the position decides orders whose verdict is the same
    either way (stock_order_error_without_permission). Raises RuntimeError when
    the position cannot be read, or when the permission is unknown and would
    change the verdict, so an unverified order is never sent.
    """
    # Match the symbol the order body sends (_build_order_body normalizes it),
    # or " AAPL " would look flat against an AAPL position.
    symbol = normalize_occ_symbol(symbol)
    if not is_stock_order(symbol, legs):
        return
    # The permission and position reads go through api_request, which records
    # each call as the tool's upstream HTTP metadata for the audit. These reads
    # are checks, not the tool's result: the order itself is sent afterwards by
    # a client that records nothing, so without this the audit would show the
    # last check instead (and a 404 permission answer, which means "shorting
    # off", would mark a placed order as failed). Put the metadata back as it was.
    saved_http_metadata = get_http_metadata()
    side = side.upper()
    try:
        short_selling_enabled: Optional[bool]
        try:
            short_selling_enabled = await get_short_selling_enabled(account_id)
        except ShortSellingUnknown:
            short_selling_enabled = None  # logged by the lookup; the position may still decide
        position_qty = (
            await get_position_qty(account_id, symbol)
            if short_selling_enabled is None or needs_position(short_selling_enabled, side)
            else 0.0
        )
    finally:
        if saved_http_metadata is None:
            clear_http_metadata()
        else:
            set_http_metadata(saved_http_metadata)
    if short_selling_enabled is None:
        error = stock_order_error_without_permission(position_qty, symbol, side, float(qty))
    else:
        error = stock_order_error(short_selling_enabled, position_qty, symbol, side, float(qty))
    if error:
        raise ValueError(error)
