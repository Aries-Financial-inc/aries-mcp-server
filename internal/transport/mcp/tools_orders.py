"""Orders Tools for Finance.dev API.

This module contains order-related tools including placing, updating,
canceling, and previewing orders, as well as chart data tools.
"""

import json
import re
from datetime import datetime, timezone
from typing import Annotated, Any, Dict, List, Literal, Optional, Sequence, Union
import httpx
from fastmcp import FastMCP
from pydantic import BaseModel, BeforeValidator, Field, field_validator

from internal.infra.observability import get_logger
from internal.infra.finance_api import get_http_client
from internal.transport.mcp.formatters.orders import (
    format_order_result,
    format_quotes,
    format_symbol_info,
    format_historical_bars,
)
from internal.transport.mcp.output_formats import format_output
from .order_side_rules import check_stock_order, is_stock_order
from .symbols import is_occ_option_symbol, normalize_occ_symbol
from .tools_common import (
    api_request,
    get_credentials_from_context,
    trim_series_to_window,
)
from .server import mcp
from .tool_description_registry import tool_options
from .tools_error_handler import safe_tool

logger = get_logger(__name__)

# Every tool that previews, sends, changes or cancels an order, stock or
# prediction. TRADING_TOOLS_ENABLED=false hides them all, for a deployment that
# must not trade: OpenAI's plugin guidelines (5.2.b) ban "execution of ... investment
# trades" in ChatGPT. preview_order is read-only, but it exists only to set up a
# trade, so it goes with them. Account, position and order-history reads stay.
TRADING_TOOL_NAMES: frozenset[str] = frozenset({
    "preview_order",
    "place_order",
    "update_order",
    "cancel_order",
    "place_prediction_order",
    "replace_prediction_order",
    "cancel_prediction_order",
    "mass_cancel_prediction_orders",
})


def apply_trading_tools_flag(server: FastMCP, enabled: bool) -> None:
    """Hide every trading tool (TRADING_TOOL_NAMES) on ``server`` unless ``enabled``.

    A disabled tool is absent from tools/list and a call to it fails as an
    unknown tool.
    """
    if enabled:
        return
    server.disable(names=set(TRADING_TOOL_NAMES))
    logger.info("Trading tools disabled", tools=sorted(TRADING_TOOL_NAMES))


# qty is a decimal string on the wire ("10", "1.5"). isdigit() used to reject
# every legal fractional quantity, so match a positive decimal instead. The
# same shape covers ratioQty and strikePrice.
_DECIMAL_STRING = r"^\d+(?:\.\d+)?$"
_QTY_PATTERN = re.compile(_DECIMAL_STRING)

# The web app carries quantities to 5 decimal places (QUANTITY_DECIMAL_PLACES).
_MAX_QTY_DECIMALS = 5


def _check_fractional_qty(
    symbol: str,
    order_type: Optional[str],
    qty: str,
    legs: Optional[Sequence[Any]] = None,
) -> bool:
    """Apply the web app's fractional-share rules; return True for a fractional qty.

    Option contracts are whole. A fractional share count is a stock MARKET
    order only, carried to at most 5 decimals. A missing ``order_type`` (a
    replace that keeps the original, unknown type) is not MARKET.
    """
    if float(qty).is_integer():
        return False
    if legs or is_occ_option_symbol(symbol):
        raise ValueError("Quantity must be a whole number: option contracts are indivisible")
    if (order_type or "").upper() != "MARKET":
        raise ValueError(
            "Quantity must be a whole number: fractional shares trade only on a MARKET order"
        )
    if len(qty.split(".")[1].rstrip("0")) > _MAX_QTY_DECIMALS:
        raise ValueError(f"Quantity supports at most {_MAX_QTY_DECIMALS} decimal places")
    return True


class OrderLeg(BaseModel):
    """One leg of a single- or multi-leg option order (finance.dev /v1/orders* legs[])."""
    side: Literal["BUY", "SELL"] = Field(
        description="Direction for this leg. BUY to buy the leg, SELL to sell it.")
    ratioQty: str = Field(pattern=_DECIMAL_STRING,
        description='Leg ratio as a decimal string. "1" for standard legs; e.g. the middle leg '
                    'of a 1-2-1 butterfly is "2". Total contracts = order qty x ratioQty.')
    securityType: Literal["CS", "OPT"] = Field(
        description="CS = common stock/ETF leg, OPT = option contract leg.")
    positionEffect: Literal["OPEN", "CLOSE"] = Field(
        description="OPEN to open a new position with this leg, CLOSE to close an existing one.")
    symbol: Optional[str] = Field(None, max_length=21,
        description="Underlying for this leg. Omit to inherit the order-level symbol. OCC option "
                    "symbols accepted; a Polygon-style 'O:' prefix is stripped automatically.")
    cfiCode: Optional[str] = Field(None, max_length=10,
        description="Optional ISO CFI code; most integrations omit this.")
    maturity: Optional[str] = Field(None, pattern=r"^\d{4}-\d{2}-\d{2}$",
        description="Option expiration date YYYY-MM-DD. Required for OPT legs.")
    strikePrice: Optional[str] = Field(None, pattern=_DECIMAL_STRING,
        description='Option strike as a decimal string, e.g. "230.00". Required for OPT legs.')
    putCall: Optional[Literal["PUT", "CALL"]] = Field(None,
        description="Option type. Required for OPT legs.")

    @field_validator("symbol", mode="before")
    @classmethod
    def _strip_polygon_prefix(cls, value: Any) -> Any:
        # Strip the "O:" prefix BEFORE the max_length check runs: a prefixed
        # 20/21-char OCC symbol is 22-23 chars and would be rejected otherwise.
        if isinstance(value, str):
            return normalize_occ_symbol(value)
        return value


def _upper(value: Any) -> Any:
    """Normalize an enum-valued order field to upper case before validation.

    ``_build_order_body`` has always upper-cased side / type / timeInForce on
    the way to the wire, so ``side="buy"`` was accepted. Running the same
    normalization as a BeforeValidator keeps that tolerance now that the
    fields are typed as Literals: lower- and mixed-case spellings still pass,
    and only a genuinely unknown value is rejected — with the allowed set
    named in the error instead of a 400 from the trading engine.
    """
    return value.upper() if isinstance(value, str) else value


# Order enum fields. These were plain `str` with no pattern, no enum and no
# description on every order tool, which left the write path the least
# constrained surface in the toolset — nothing told a model whether side was
# "buy", "BUY" or "B". The value sets are the OpenAPI enums for
# PlaceOrdRequest / ReplaceOrdRequest / CancelOrdRequest (OrderSideEnum,
# OrderTypeEnum, TimeInForceEnum).
#
# The prose is deliberately short. The enum list beside each field already
# names every legal value, which was the actual gap; these strings carry only
# what the value names do not say. Each one ships on four order tools inside a
# per-request schema that is re-sent on every LLM turn, so length is a
# recurring cost, not a one-off.
_SIDE_DESCRIPTION = (
    "SELL closes a long; SELL_SHORT opens a short; BUY_TO_COVER closes one. "
    "Allowed sides depend on the position and the account's short-selling permission."
)
_TYPE_DESCRIPTION = (
    "LIMIT and STOP_LIMIT require price; STOP and STOP_LIMIT require stop_price."
)
_TIF_DESCRIPTION = "DAY unless the user asks otherwise."

OrderSideParam = Annotated[
    Literal["BUY", "SELL", "SELL_SHORT", "BUY_TO_COVER"],
    Field(description=_SIDE_DESCRIPTION),
    BeforeValidator(_upper),
]
OrderTypeParam = Annotated[
    Literal["MARKET", "LIMIT", "STOP", "STOP_LIMIT"],
    Field(description=_TYPE_DESCRIPTION),
    BeforeValidator(_upper),
]
OrderTimeInForceParam = Annotated[
    Literal["DAY", "GTC", "IOC", "FOK", "EXTENDED_HOURS",
            "AT_THE_OPENING", "AT_THE_CLOSE"],
    Field(description=_TIF_DESCRIPTION),
    BeforeValidator(_upper),
]

# Optional variants for the replace path, where every field is "send it only to
# change it". The default moves from "" to None: `_build_update_order_body`
# gates each field behind a plain truthiness check, so both spellings mean
# "omit", but "" is not a member of the Literal and None is.
OptionalOrderSideParam = Annotated[
    Optional[Literal["BUY", "SELL", "SELL_SHORT", "BUY_TO_COVER"]],
    Field(default=None, description=_SIDE_DESCRIPTION + " Omit to leave unchanged."),
    BeforeValidator(_upper),
]
OptionalOrderTypeParam = Annotated[
    Optional[Literal["MARKET", "LIMIT", "STOP", "STOP_LIMIT"]],
    Field(default=None, description=_TYPE_DESCRIPTION + " Omit to leave unchanged."),
    BeforeValidator(_upper),
]
OptionalOrderTimeInForceParam = Annotated[
    Optional[Literal["DAY", "GTC", "IOC", "FOK", "EXTENDED_HOURS",
                     "AT_THE_OPENING", "AT_THE_CLOSE"]],
    Field(default=None, description=_TIF_DESCRIPTION + " Omit to leave unchanged."),
    BeforeValidator(_upper),
]

OrderQtyParam = Annotated[
    str,
    Field(pattern=_DECIMAL_STRING,
          description='Shares or contracts as a positive decimal string ("10"). '
                      'For a multi-leg order, the number of spread units.'),
]

CancelDisplayQtyParam = Annotated[
    Optional[str],
    Field(
        pattern=_DECIMAL_STRING,
        description="Original order quantity from get_account_orders, for display only. "
                    "Omit if unknown. Never sent to the cancellation endpoint.",
    ),
]


def _coerce_legs_json(value: Any) -> Any:
    """Accept a JSON-encoded ``legs`` array as well as a real array.

    fastmcp 3.4.2 does not pre-parse JSON strings for structured params, and
    models do sometimes send ``legs`` as a stringified array. Parsing here means
    such a call still reaches the typed validation below (and gets a field-level
    error) instead of dying on ``Input should be a valid list``.
    """
    if isinstance(value, str):
        try:
            return json.loads(value)
        except json.JSONDecodeError as exc:
            raise ValueError(f"legs must be a JSON array of leg objects: {exc}") from exc
    return value


# Shared ``legs`` parameter for place / preview / replace. Declared via
# Annotated (rather than a Field default) so a direct Python call that omits
# legs still receives None instead of a FieldInfo sentinel. Field must precede
# BeforeValidator: the other order makes pydantic emit the length bounds as
# minLength/maxLength on the property instead of minItems/maxItems on the array.
OrderLegsParam = Annotated[
    Optional[List[OrderLeg]],
    Field(min_length=1, max_length=4,
          description="Option legs. Omit for plain equity orders. 1 leg = single option order; "
                      "2-4 legs = spread (vertical, straddle, butterfly, condor, ...)."),
    BeforeValidator(_coerce_legs_json),
]


def _leg_as_dict(index: int, raw_leg: Union[OrderLeg, Dict[str, Any]]) -> Dict[str, Any]:
    """Coerce a typed OrderLeg or plain dict into the dict form _format_leg reads."""
    if isinstance(raw_leg, OrderLeg):
        return raw_leg.model_dump(exclude_none=True)
    if isinstance(raw_leg, dict):
        return raw_leg
    raise ValueError(
        f"Leg {index}: each leg must be a dictionary, "
        f"got {raw_leg.__class__.__name__}"
    )


def _required_leg_field(leg: Dict[str, Any], index: int, field: str) -> Any:
    if field not in leg:
        raise ValueError(f"Leg {index}: must have '{field}' field")
    return leg[field]


def _validated_ratio_qty(value: Any, index: int) -> Any:
    # ratioQty multiplies the contract count, so an empty/zero/non-numeric
    # value has to fail here with a named error rather than upstream.
    if not _QTY_PATTERN.match(str(value)) or float(str(value)) <= 0:
        raise ValueError(
            f"Leg {index}: 'ratioQty' must be a positive decimal string, "
            f"got {value!r}"
        )
    return value


def _validated_cfi_code(value: str, index: int) -> str:
    if len(value) > 10:
        raise ValueError(f"Leg {index}: 'cfiCode' must be at most 10 characters")
    return value


def _validated_maturity(value: Any, index: int) -> Any:
    # The schema only pattern-checks the shape, so "2026-13-45" passes.
    # Parse it here so an impossible date fails with a named error.
    try:
        datetime.strptime(str(value), "%Y-%m-%d")
    except ValueError as exc:
        raise ValueError(
            f"Leg {index}: 'maturity' must be a real YYYY-MM-DD date, "
            f"got {value!r}"
        ) from exc
    return value


def _validated_strike_price(value: Any, index: int) -> Any:
    if not _QTY_PATTERN.match(str(value)):
        raise ValueError(
            f"Leg {index}: 'strikePrice' must be a decimal string, "
            f"got {value!r}"
        )
    return value


def _check_opt_contract_fields(
    formatted_leg: Dict[str, Any], index: int, order_symbol: str
) -> None:
    """An OPT leg has to identify a contract. Either maturity + strikePrice +
    putCall, or a symbol that already encodes all three (OCC/OSI form)."""
    leg_symbol = formatted_leg.get("symbol") or order_symbol
    if is_occ_option_symbol(leg_symbol or ""):
        return
    for field in ("maturity", "strikePrice", "putCall"):
        if not formatted_leg.get(field):
            raise ValueError(
                f"Leg {index}: OPT legs must have '{field}' field "
                f"(or an OCC option symbol that encodes it)"
            )


def _format_leg(
    index: int, raw_leg: Union[OrderLeg, Dict[str, Any]], order_symbol: str
) -> Dict[str, Any]:
    leg = _leg_as_dict(index, raw_leg)

    formatted_leg: Dict[str, Any] = {
        "side": _required_leg_field(leg, index, "side").upper(),
        "ratioQty": _validated_ratio_qty(_required_leg_field(leg, index, "ratioQty"), index),
        "securityType": _required_leg_field(leg, index, "securityType").upper(),
        "positionEffect": _required_leg_field(leg, index, "positionEffect").upper(),
    }

    optional_fields = {
        "symbol": normalize_occ_symbol,
        "cfiCode": lambda v: _validated_cfi_code(v, index),
        "maturity": lambda v: _validated_maturity(v, index),
        "strikePrice": lambda v: _validated_strike_price(v, index),
        "putCall": str.upper,
    }
    for field, convert in optional_fields.items():
        if field in leg:
            formatted_leg[field] = convert(leg[field])

    if formatted_leg["securityType"] == "OPT":
        _check_opt_contract_fields(formatted_leg, index, order_symbol)

    return formatted_leg


def _format_legs(
    legs: Sequence[Union[OrderLeg, Dict[str, Any]]],
    order_symbol: str,
) -> List[Dict[str, Any]]:
    """Validate and normalize the legs array for an order body.

    Accepts typed ``OrderLeg`` instances (the MCP tool surface) as well as plain
    dicts (internal callers and tests). The typed schema already rejects most
    malformed legs; this stays as the second layer for dict callers.

    Returns:
        List of formatted leg dictionaries
    """
    if not 1 <= len(legs) <= 4:
        raise ValueError(f"legs must contain between 1 and 4 legs, got {len(legs)}")

    return [_format_leg(index, raw_leg, order_symbol) for index, raw_leg in enumerate(legs)]


def _build_order_body(
    account_id: str,    
    symbol: str,
    side: str,
    type: str,
    qty: str,
    time_in_force: str,
    clientId: Optional[str] = None,
    price: Optional[str] = None,
    stop_price: Optional[str] = None,
    currency: Optional[str] = None,
    exdestination: Optional[str] = None,
    legs: Optional[Sequence[Union[OrderLeg, Dict[str, Any]]]] = None
) -> Dict[str, Any]:
    """
    Helper function to build order body from parameters.
    
    Returns:
        Formatted order body dictionary
    """
    # Build the order body. Options data tools return Polygon-style "O:"
    # tickers; the order API wants the bare OCC symbol, so strip the prefix.
    order_body: Dict[str, Any] = {
        "tradingAccountId": account_id,
        "symbol": normalize_occ_symbol(symbol),
        "type": type.upper(),
        "side": side.upper(),
        "timeInForce": time_in_force.upper()
    }
    if not _QTY_PATTERN.match(qty) or float(qty) <= 0:
        raise ValueError("Quantity must be a positive number")
    if _check_fractional_qty(symbol, type, qty, legs):
        # The web app sends every stock market order as DAY; a fractional one
        # has no other time in force there.
        order_body["timeInForce"] = "DAY"
    # A whole-number qty keeps the historically verified int wire form. Decimal
    # strings are a new capability (isdigit() rejected them outright before), and
    # that string form still needs a staging E2E confirmation before prod.
    order_body["qty"] = int(float(qty)) if float(qty).is_integer() else qty
    # Add optional fields
    if price:
        order_body["price"] = price
    if stop_price:
        order_body["stopPrice"] = stop_price
    if clientId:
        order_body["clientId"] = clientId
    if currency:
        order_body["currency"] = currency
    if exdestination:
        order_body["exdestination"] = exdestination

    # Process and validate legs if provided
    if legs:
        order_body["legs"] = _format_legs(legs, symbol)

    return order_body


@mcp.tool(**tool_options("place_order"))
@safe_tool
async def place_order(account_id: str, symbol: str, side: OrderSideParam, type: OrderTypeParam, qty: OrderQtyParam, time_in_force: OrderTimeInForceParam, exdestination: str, clientId: Optional[str] = None, price: Optional[str] = None, stop_price: Optional[str] = None, currency: Optional[str] = None, legs: OrderLegsParam = None, output_type: int = 0) -> Dict[str, Any]:
    """
    Args:
        account_id: Account ID for the order (required)
        symbol: Trading symbol
        side: BUY, SELL, SELL_SHORT or BUY_TO_COVER
        type: MARKET, LIMIT, STOP or STOP_LIMIT
        qty: Order quantity as a positive decimal string
        time_in_force: DAY, GTC, IOC, FOK, EXTENDED_HOURS, AT_THE_OPENING or AT_THE_CLOSE
        exdestination: Execution destination (required). Example: "MNGD".
        clientId: Broker-assigned client/group identifier (optional). OMIT unless
            Aries support gave you a value — this is NOT an idempotency key, and
            the trading engine rejects made-up values with "TE: Unknown Group".
        price: Price (optional, for limit orders)
        stop_price: Stop price (optional, for stop orders)
        currency: Currency (optional)
        legs: Array of 1-4 legs for option orders (optional; omit for plain equity orders)
            Each leg should contain:
            - side: Side is trade action available options: BUY, SELL.
            - ratioQty: Ratio quantity for leg, as a decimal string.
            - securityType: Security type, Available options: CS, OPT.
            - positionEffect: Position effect Available options: OPEN, CLOSE.
            - symbol: Trading symbol (e.g., "AAPL") (optional) Maximum string length: 21 characters.
            - cfiCode: CFI code (optional) Maximum string length: 10 characters.
            - maturity: Maturity date in YYYY-MM-DD format (required for OPT legs)
            - strikePrice: Strike price (required for OPT legs)
            - putCall: PUT, CALL (required for OPT legs)
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    try:
        # Get bearer_token and session IDs from context (upstream token from OAuth)
        bearer_token, _, mcp_session_id, user_session_id = await get_credentials_from_context()
        
        # Build the order body using helper function
        order_body = _build_order_body(
            account_id=account_id,
            symbol=symbol,
            side=side,
            type=type,
            qty=qty,
            time_in_force=time_in_force,
            clientId=clientId,
            price=price,
            stop_price=stop_price,
            currency=currency,
            exdestination=exdestination,
            legs=legs
        )
        await check_stock_order(account_id, symbol, side, qty, legs)

        # Use HTTP client with request headers if available, otherwise use env token
        client = await get_http_client(
            bearer_token=bearer_token, 
            account_id=account_id,
            mcp_session_id=mcp_session_id,
            user_session_id=user_session_id,
        )
        logger.debug("Placing order")
        response = await client.post("/v1/orders", json=order_body)
        response.raise_for_status()
        data = response.json()
        return format_output(
            format_order_result(data, operation="place", request_data=order_body),
            output_type,
        )
        
    except ValueError as e:
        error_response = {
            "error": "ValidationError",
            "message": str(e)
        }
        logger.error("Validation error in place_order", **error_response)
        return error_response
    except httpx.HTTPStatusError as e:
        error_response = {
            "error": f"HTTP {e.response.status_code}",
            "message": e.response.text,
            "url": str(e.request.url)
        }
        logger.error("HTTP error in place_order", **error_response)
        return error_response
    except Exception as e:
        error_response = {
            # `type` is shadowed by the order-type parameter here, so
            # type(e) would call a str and raise TypeError.
            "error": e.__class__.__name__,
            "message": str(e)
        }
        logger.error("Exception in place_order", exc_info=True, **error_response)
        return error_response


def _build_update_order_body(
    origClOrdId: str,
    accountId: str,
    symbol: str,
    clientId: Optional[str] = None,
    side: Optional[str] = "",
    type: Optional[str] = "",
    qty: Optional[str] = "",
    price: Optional[str] = None,
    stop_price: Optional[str] = None,
    time_in_force: Optional[str] = "",
    currency: Optional[str] = None,
    legs: Optional[Sequence[Union[OrderLeg, Dict[str, Any]]]] = None
) -> Dict[str, Any]:
    """
    Helper function to build update order body from parameters.
    
    Returns:
        Formatted update order body dictionary
    """
    # Build the update order body with required fields
    order_body: Dict[str, Any] = {
        "origClOrdId": origClOrdId,
        "tradingAccountId": accountId,
        "symbol": normalize_occ_symbol(symbol)
    }
    
    # Add optional fields only if they are provided (not empty strings)
    if clientId:
        order_body["clientId"] = clientId
    if side:
        order_body["side"] = side.upper()
    if type:
        order_body["type"] = type.upper()
    fractional = False
    if qty:
        # Same validation as the place path — the old isdigit() check meant a
        # fractional-qty order could be placed but never replaced.
        if not _QTY_PATTERN.match(qty) or float(qty) <= 0:
            raise ValueError("Quantity must be a positive number")
        fractional = _check_fractional_qty(symbol, type, qty, legs)
        order_body["qty"] = qty
    if price:
        order_body["price"] = price
    if stop_price:
        order_body["stopPrice"] = stop_price
    if time_in_force:
        order_body["timeInForce"] = time_in_force.upper()
    if fractional:
        # As on the place path: a fractional market order is a DAY order.
        order_body["timeInForce"] = "DAY"
    if currency:
        order_body["currency"] = currency
    if legs:
        order_body["legs"] = _format_legs(legs, symbol)

    return order_body


@mcp.tool(**tool_options("update_order"))
@safe_tool
async def update_order(origClOrdId: str, account_id: str, symbol: str, clientId: Optional[str] = None, side: OptionalOrderSideParam = None, type: OptionalOrderTypeParam = None, qty: Optional[str] = "", price: Optional[str] = None, stop_price: Optional[str] = None, time_in_force: OptionalOrderTimeInForceParam = None, currency: Optional[str] = None, legs: OrderLegsParam = None, output_type: int = 0) -> Dict[str, Any]:
    """
    Args:
        origClOrdId: Original client order ID to update (required)
        account_id: Account ID (required)
        symbol: Trading symbol (required)
        clientId: Broker-assigned client/group identifier (optional). OMIT unless
            Aries support gave you a value — this is NOT an idempotency key, and
            the trading engine rejects made-up values with "TE: Unknown Group".
        side: BUY, SELL, SELL_SHORT or BUY_TO_COVER (optional; omit to leave unchanged)
        type: MARKET, LIMIT, STOP or STOP_LIMIT (optional; omit to leave unchanged)
        qty: Order quantity (as string) (optional)
        price: Price (optional, for limit orders)
        stop_price: Stop price (optional, for stop orders)
        time_in_force: DAY, GTC, IOC, FOK, EXTENDED_HOURS, AT_THE_OPENING or AT_THE_CLOSE (optional; omit to leave unchanged)
        currency: Currency (optional)
        legs: Array of 1-4 legs for option orders (optional; omit for plain equity orders).
            Same leg fields as place_order. Pass the complete leg set the
            replacement order should carry.
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    # Get bearer_token and session IDs from context or HTTP headers
    bearer_token, _, mcp_session_id, user_session_id = await get_credentials_from_context()

    # Use HTTP client with request headers if available, otherwise use env token
    client = await get_http_client(
        bearer_token=bearer_token,
        account_id=account_id,
        mcp_session_id=mcp_session_id,
        user_session_id=user_session_id,
    )

    # Build the update order body using helper function
    order_body = _build_update_order_body(
        origClOrdId=origClOrdId,
        accountId=account_id,
        symbol=symbol,
        clientId=clientId,
        side=side,
        type=type,
        qty=qty,
        price=price,
        stop_price=stop_price,
        time_in_force=time_in_force,
        currency=currency,
        legs=legs
    )

    # The edit form checks the order's side and quantity together. A replace that
    # sends only one keeps the other from the original order, which is not known
    # here, so a stock replace must send both.
    if (side or qty) and is_stock_order(symbol, legs):
        if not (side and qty):
            raise ValueError(
                "Send both side and qty (from the open order) to change either, "
                "so the replacement can be checked against the position"
            )
        await check_stock_order(account_id, symbol, side, qty, legs)

    logger.debug("Updating order")
    response = await client.post("/v1/orders/replace", json=order_body)
    response.raise_for_status()

    data = response.json()
    return format_output(
        format_order_result(data, operation="replace", request_data=order_body),
        output_type,
    )


@mcp.tool(**tool_options("cancel_order"))
@safe_tool
async def cancel_order(origClOrdId: str, account_id: str, symbol: str, side: OptionalOrderSideParam = None, securityType: Optional[str] = "", putCall: Optional[str] = "", strikePrice: Optional[str] = "", maturity: Optional[str] = "", qty: CancelDisplayQtyParam = None, output_type: int = 0) -> Dict[str, Any]:
    """
    Args:
        origClOrdId: Original client order ID to cancel (required)
        account_id: Account ID (required)
        symbol: Trading symbol (required)
        side: BUY, SELL, SELL_SHORT or BUY_TO_COVER. Optional on this tool, but
            /v1/orders/cancel lists side as required — pass the side of the order
            being cancelled or the cancel is likely to be rejected upstream.
        securityType: Security type (e.g., "CS", "OPT") (optional)
        putCall: Put or call (e.g., "PUT", "CALL") (optional)
        strikePrice: Strike price (optional)
        maturity: Maturity date in YYYY-MM-DD format (optional)
        qty: Original order quantity for display only (optional; omit if unknown).
            Not sent to the cancellation endpoint.
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    if qty is not None and (not _QTY_PATTERN.fullmatch(qty) or float(qty) <= 0):
        return {"error": "ValidationError", "message": "Quantity must be a positive number"}

    # Only send the option-identification fields that were actually
    # provided — the previous empty-string defaults were sent verbatim.
    cancel_body: Dict[str, Any] = {
        "origClOrdId": origClOrdId,
        "tradingAccountId": account_id,
        "symbol": normalize_occ_symbol(symbol)
    }
    if side:
        cancel_body["side"] = side
    if securityType:
        cancel_body["securityType"] = securityType
    if putCall:
        cancel_body["putCall"] = putCall
    if strikePrice:
        cancel_body["strikePrice"] = strikePrice
    if maturity:
        cancel_body["maturity"] = maturity

    response = await api_request("POST", "/v1/orders/cancel", json=cancel_body)
    response.raise_for_status()
    data = response.json()

    # A 200 body with success=false / status=REJECTED is a failed cancel —
    # surface it as a structured error instead of a "Cancel Order" table.
    if isinstance(data, dict) and (
        data.get("success") is False or str(data.get("status", "")).upper() == "REJECTED"
    ):
        return {
            "error": "OrderCancelRejected",
            "message": str(data.get("text") or "Cancel rejected by trade service"),
            "status": data.get("status"),
            "origClOrdId": data.get("origClOrdId", origClOrdId),
            "clOrdId": data.get("clOrdId"),
            "retryable": False,
            "hint": (
                "The order is likely mid-fill, already terminal "
                "(filled/canceled/expired), or the origClOrdId is unknown. "
                "Check its current state with get_account_orders before "
                "deciding to retry."
            ),
        }

    return format_output(
        format_order_result(data, operation="cancel", request_data={**cancel_body, "qty": qty}),
        output_type,
    )


@mcp.tool(**tool_options("preview_order"))
@safe_tool
async def preview_order(account_id: str, symbol: str, side: OrderSideParam, type: OrderTypeParam, qty: OrderQtyParam, time_in_force: OrderTimeInForceParam, clientId: Optional[str] = None, price: Optional[str] = None, stop_price: Optional[str] = None, currency: Optional[str] = None, exdestination: Optional[str] = None, legs: OrderLegsParam = None, output_type: int = 0) -> Dict[str, Any]:
    """
    Args:
        account_id: Account ID for the order (required)
        symbol: Trading symbol
        side: BUY, SELL, SELL_SHORT or BUY_TO_COVER
        type: MARKET, LIMIT, STOP or STOP_LIMIT
        qty: Order quantity as a positive decimal string
        time_in_force: DAY, GTC, IOC, FOK, EXTENDED_HOURS, AT_THE_OPENING or AT_THE_CLOSE
        exdestination: Execution destination (optional here, but required by
            place_order). Example: "MNGD".
        clientId: Broker-assigned client/group identifier (optional). OMIT unless
            Aries support gave you a value — this is NOT an idempotency key, and
            the trading engine rejects made-up values with "TE: Unknown Group".
        price: Price (optional, for limit orders)
        stop_price: Stop price (optional, for stop orders)
        currency: Currency (optional)
        legs: Array of 1-4 legs for option orders (optional; omit for plain equity orders)
            Each leg should contain:
            - side: Side BUY, SELL (required) - maps to tradeAction
            - ratioQty: Ratio quantity for leg, as a decimal string (required)
            - securityType: Security type CS OR OPT (required)
            - positionEffect: Position effect OPEN, CLOSE (required)
            - symbol: Trading symbol (e.g., "AAPL") (optional)
            - cfiCode: CFI code (optional)
            - maturity: Maturity date in YYYY-MM-DD format (required for OPT legs)
            - strikePrice: Strike price (required for OPT legs)
            - putCall: PUT, CALL (required for OPT legs)
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    try:
        # Get bearer_token and session IDs from context or HTTP headers
        bearer_token, _, mcp_session_id, user_session_id = await get_credentials_from_context()
        
        # Use HTTP client with request headers if available, otherwise use env token
        client = await get_http_client(
            bearer_token=bearer_token, 
            account_id=account_id,
            mcp_session_id=mcp_session_id,
            user_session_id=user_session_id,
        )

        # Build the order body using helper function
        order_body = _build_order_body(
            account_id=account_id,
            symbol=symbol,
            side=side,
            type=type,
            qty=qty,
            time_in_force=time_in_force,
            clientId=clientId,
            price=price,
            stop_price=stop_price,
            currency=currency,
            exdestination=exdestination,
            legs=legs
        )
        await check_stock_order(account_id, symbol, side, qty, legs)

        logger.debug("Previewing order")
        response = await client.post("/v1/orders/preview", json=order_body)
        response.raise_for_status()
        data = response.json()
        if "cost" in data:
            data["estimatedCost"] = data.pop("cost")
        return format_output(
            format_order_result(data, operation="preview", request_data=order_body),
            output_type,
        )
        
    except ValueError as e:
        error_response = {
            "error": "ValidationError",
            "message": str(e)
        }
        logger.error("Validation error in preview_order", **error_response)
        return error_response
    except httpx.HTTPStatusError as e:
        error_response = {
            "error": f"HTTP {e.response.status_code}",
            "message": e.response.text,
            "url": str(e.request.url)
        }
        logger.error("HTTP error in preview_order", **error_response)
        return error_response
    except Exception as e:
        error_response = {
            # `type` is shadowed by the order-type parameter here, so
            # type(e) would call a str and raise TypeError.
            "error": e.__class__.__name__,
            "message": str(e)
        }
        logger.error("Exception in preview_order", exc_info=True, **error_response)
        return error_response


@mcp.tool(**tool_options("get_symbol_information"))
@safe_tool
async def get_symbol_information(symbol: str, output_type: int = 0) -> Dict[str, Any]:
    """
    Args:
        symbol: Trading symbol (e.g., AAPL, MSFT)
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    response = await api_request("GET", "/v1/chart/symbols", params={"symbol": symbol})
    response.raise_for_status()
    data = response.json()
    
    # Use dedicated symbol info viz-json format
    return format_output(format_symbol_info(data), output_type)


def _date_to_unix_timestamp(date_str: str) -> int:
    """
    Convert a date string in YYYY-MM-DD format to Unix timestamp (seconds).
    
    Args:
        date_str: Date in YYYY-MM-DD format (e.g., "2024-01-15")
    
    Returns:
        Unix timestamp in seconds (UTC midnight of the given date)
    
    Raises:
        ValueError: If date format is invalid
    """
    try:
        dt = datetime.strptime(date_str, "%Y-%m-%d")
        # Set to UTC timezone at midnight
        dt = dt.replace(tzinfo=timezone.utc)
        return int(dt.timestamp())
    except ValueError as e:
        raise ValueError(f"Invalid date format '{date_str}'. Expected YYYY-MM-DD format.") from e


@mcp.tool(**tool_options("get_historical_bars"))
@safe_tool
async def get_historical_bars(
    symbol: str,
    resolution: str,
    from_date: str,
    to_date: str,
    chart_type: Literal["candlestick", "hollowCandle", "heikinAshi", "bar", "highLow", "hlcArea", "volumeCandle", "area", "baseline", "line", "stepLine", "lineWithMarkers", "histogram"] = "candlestick",
    output_type: int = 0
) -> Dict[str, Any]:
    """
    Args:
        symbol: Trading symbol (e.g., AAPL, MSFT)
        resolution: default is D. Time resolution (e.g., "1", "5", "15", "60", "D", "W", "M")
        from_date: default is 30 days ago. Start date in YYYY-MM-DD format (e.g., "2024-01-01")
        to_date: default is today. End date in YYYY-MM-DD format (e.g., "2024-12-31")
        chart_type: Chart visualization type (optional, default: "candlestick"). Options: candlestick, hollowCandle, heikinAshi, bar, highLow, hlcArea, volumeCandle, area, baseline, line, stepLine, lineWithMarkers, histogram
        output_type: Output format - 0=markdown (default), 1=viz-json candlestick chart, 2=chart data
    """
    # Convert date strings to Unix timestamps. `from` anchors to 00:00:00Z and
    # `to` to 23:59:59Z so a single-day range is valid (upstream rejects
    # from >= to) and the final day's bars are included in the window.
    from_timestamp = _date_to_unix_timestamp(from_date)
    to_timestamp = _date_to_unix_timestamp(to_date) + 86399

    params = {
        "symbol": symbol,
        "resolution": resolution,
        "from": from_timestamp,
        "to": to_timestamp
    }
    response = await api_request("GET", "/v1/chart/history", params=params)
    response.raise_for_status()
    data = response.json()
    # Upstream widens the window (returns bars before `from`); trim back to the
    # request so windowed calculations built on this output stay correct.
    data = trim_series_to_window(data, from_timestamp, to_timestamp)

    return format_output(format_historical_bars(data, symbol, resolution, chart_type=chart_type), output_type)


@mcp.tool(**tool_options("get_quotes"))
@safe_tool
async def get_quotes(symbols: str, output_type: int = 0) -> Dict[str, Any]:
    """
    Args:
        symbols: Comma-separated list of symbols (e.g., "AAPL,MSFT,GOOGL")
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    response = await api_request("GET", "/v1/chart/quotes", params={"symbols": symbols})
    response.raise_for_status()
    data = response.json()
    return format_output(format_quotes(data), output_type)
