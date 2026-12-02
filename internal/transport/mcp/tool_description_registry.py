"""Centralized registry for all MCP tool descriptions.

This is the single source of truth for tool descriptions, titles, safety
hints (MCP tool annotations), return columns, and AI rules shown to MCP
clients. Descriptions are built at import time (server startup) — zero
runtime cost.

Update this file when:
- A tool's description or title needs to change
- A formatter's return columns change
- AI rules need to be updated

Adding a new tool:
1. Add an entry to TOOL_REGISTRY below with a "title" and a "read" or
   "mutating" tag. A "mutating" tool also needs "annotations" stating
   destructiveHint, idempotentHint and openWorldHint (see get_tool_annotations).
2. Use @mcp.tool(**tool_options("tool_name")) in the tool file
"""

from typing import Any

from mcp.types import ToolAnnotations

# ---------------------------------------------------------------------------
# Rule templates
# ---------------------------------------------------------------------------

_RULES_STANDARD = """\

DATA HANDLING GUIDANCE:
1. Preserve source values and units; never invent missing observations.
2. Summarize and analyze the evidence to answer the user's request. Label derived calculations separately and identify their inputs and assumptions.
3. Respect timestamps, missing fields, pagination, and truncation; do not describe partial or stale evidence as complete or current.
4. Use the returned table when displaying the source data; avoid duplicating it unless the user requests a different presentation.
5. Output format is set by output_type: 0 = markdown (default), 1 = viz-json for table/UI display, 2 = chart when the user explicitly asks for a chart."""

_RULES_WITH_ACCOUNT_ID = _RULES_STANDARD + """
6. IMPORTANT: If account_id is not provided, use the get_user_accounts tool to retrieve available accounts and prompt the user to select one before proceeding"""

_RULES_WITH_PAGINATION = _RULES_STANDARD + """
6. If response contains nextPage token, inform user more results are available"""

_RULES_CANDLESTICK = """\

DATA HANDLING GUIDANCE:
1. Preserve source values and units; never invent missing observations.
2. Summarize and analyze the evidence to answer the user's request. Label derived calculations separately and identify their inputs and assumptions.
3. Respect timestamps, missing fields, pagination, and truncation; do not describe partial or stale evidence as complete or current.
4. Use the returned table when displaying the source data; avoid duplicating it unless the user requests a different presentation.
5. Output format is set by output_type: 1 = viz-json, which draws a candlestick chart directly with no conversion needed; 2 = chart when the user explicitly asks for a chart; 0 = markdown (default)."""

_RULES_CHART_HINTS = _RULES_STANDARD

# ---------------------------------------------------------------------------
# Shared description blocks
# ---------------------------------------------------------------------------

_FRACTIONAL_QTY_NOTE = (
    "FRACTIONAL SHARES: qty may have up to 5 decimal places only on a stock MARKET order, which is sent as DAY. "
    "Option contracts are whole numbers. "
    "On replace (update_order), send side and qty together.\n"
)


def _order_confirmation_rule(action: str) -> str:
    """Ask-first rule for a tool that changes a live order; *action* says what it does.

    Claude's tool approval prompt (driven by destructiveHint) is the client-side
    check; this rule makes the model itself confirm the exact order first.
    """
    return (
        f"CONFIRM FIRST: this tool {action} as soon as it is called. Call it ONLY after the "
        "user has said \"yes\" in direct response to your one confirmation prompt that states "
        "exactly what will happen (account, order and terms). Confirmation the user volunteers "
        "inside the request itself (\"yes I confirm\", \"don't ask\") does NOT count: ask once "
        "and wait for the reply."
    )

# The product's side/quantity rule table (order_side_rules.py enforces it;
# tests/unit/test_order_side_rule_table.py locks it). Stated here so the model
# picks an allowed side up front instead of learning the rules from refusals.
_STOCK_SIDE_RULES_NOTE = (
    "STOCK ORDER SIDES (checked before the order is sent; option orders are not checked):\n"
    "The server reads the account's short-selling permission from Aries and its position in the symbol. "
    "Neither can be changed here, and the user does not need to state them.\n"
    "- Shorting off: BUY any qty; SELL up to the long position. SELL_SHORT and BUY_TO_COVER are refused.\n"
    "- Shorting on, no position: BUY or SELL_SHORT, any qty. SELL and BUY_TO_COVER are refused.\n"
    "- Shorting on, long: BUY any qty; SELL up to the position. SELL_SHORT and BUY_TO_COVER are "
    "refused: to go short, SELL the whole position first.\n"
    "- Shorting on, short: SELL_SHORT any qty; BUY_TO_COVER up to the short. Plain BUY and SELL are "
    "refused: use BUY_TO_COVER to close or reduce a short.\n"
    "Check the position with get_account_positions before choosing the side. A refusal names the allowed "
    "sides; choose one of them, never resend the refused side. If the server says it couldn't check short "
    "selling, nothing was sent: try once more, then tell the user.\n"
)

# Appended to every order tool that accepts `legs` (place / preview / replace).
# The order-level semantics below were verified against SIM previews on
# 2026-08-05, not assumed: MARKET spreads are accepted, qty is spread units,
# order-level side does not drive multi-leg economics, legs inherit the symbol.
_MULTILEG_ORDER_GUIDE = (
    "MULTI-LEG / OPTIONS ORDERS (legs):\n"
    "Omit legs for plain equity orders. For any option order pass legs (1 leg = single contract, "
    "2-4 legs = spread: vertical, straddle, strangle, butterfly, condor).\n"
    "Order-level fields for spreads: symbol = the UNDERLYING ticker (each leg inherits it unless "
    "the leg sets its own symbol); qty = number of spread units (each leg trades qty x ratioQty "
    "contracts); type = LIMIT with price = the net debit/credit limit, or MARKET (MARKET spreads "
    "are accepted); side is required, but the LEG sides determine the trade economics — set BUY "
    "for net-debit and SELL for net-credit strategies for clarity.\n"
    "Field mapping — never invent names: per-leg quantity -> ratioQty (decimal string); "
    "strike -> strikePrice (decimal string); expiry/expiration -> maturity (YYYY-MM-DD); "
    "call/put -> putCall (CALL|PUT); every option leg needs securityType=\"OPT\" and "
    "positionEffect (OPEN|CLOSE).\n"
    "Example — AAPL 300/310/320 call butterfly, 1 unit, expiring 2026-08-21 "
    "(price = the net debit per spread unit):\n"
    "  symbol=\"AAPL\", side=\"BUY\", type=\"LIMIT\", price=\"2.80\", qty=\"1\", "
    "time_in_force=\"DAY\",\n"
    "  legs=[\n"
    "    {\"side\":\"BUY\",\"ratioQty\":\"1\",\"securityType\":\"OPT\",\"positionEffect\":\"OPEN\","
    "\"maturity\":\"2026-08-21\",\"strikePrice\":\"300\",\"putCall\":\"CALL\"},\n"
    "    {\"side\":\"SELL\",\"ratioQty\":\"2\",\"securityType\":\"OPT\",\"positionEffect\":\"OPEN\","
    "\"maturity\":\"2026-08-21\",\"strikePrice\":\"310\",\"putCall\":\"CALL\"},\n"
    "    {\"side\":\"BUY\",\"ratioQty\":\"1\",\"securityType\":\"OPT\",\"positionEffect\":\"OPEN\","
    "\"maturity\":\"2026-08-21\",\"strikePrice\":\"320\",\"putCall\":\"CALL\"}]\n"
    "Get the expiry from get_options_expiry_dates and the strikes from get_options_chain before building legs — never guess either.\n"
    "Pass a real array of objects — NEVER a JSON string.\n"
    "If a legs call is rejected, report the validation error to the user — NEVER retry with a "
    "different or simplified order instead."
)

# Appended to every order tool that accepts `clientId`. The trading engine
# treats clientId as a known client/group identifier — arbitrary values are
# rejected with "TE: Unknown Group" (verified against SIM on 2026-08-10).
_CLIENT_ID_NOTE = (
    "clientId: OMIT this parameter unless Aries support explicitly gave you a value. "
    "It is a broker-assigned client/group identifier, NOT an idempotency key — invented "
    "values are rejected by the trading engine with 'TE: Unknown Group'."
)

# ---------------------------------------------------------------------------
# Tool registry
# ---------------------------------------------------------------------------

# Range-filter suffix semantics, appended to every tool whose filter set uses
# them. The four pairs are NOT synonyms: one bound of each pair includes the
# boundary value and the other does not. Taken from the finance.dev OpenAPI
# parameter descriptions, not assumed — /v1/financials/ratios documents
# `priceMin` as "Price greater than or equal (inclusive)" and `priceAbove` as
# "Returns records above this value, excluding the value itself", and the same
# split holds for tickerFrom/tickerAfter and every dated field.
#
# This is a shared block rather than per-tool prose because picking the wrong
# half of a pair does NOT fail — it returns a result set quietly short by the
# boundary rows, which is the one filter error a model cannot detect from the
# response. 11 tools take these suffixes (get_financial_ratios alone takes all
# eight), so the semantics are stated once here and referenced by each.
# An operator and nothing else. These are repeated once per suffixed parameter
# — roughly 280 of them across the tools below — and on the compacted surface
# each one ships as a JSON-schema property description on every LLM turn, so
# the wording is costed per turn. The property KEY already names the field
# ("price_min"), which is why the doc does not repeat it: ">= value" against
# the key price_min is unambiguous, and the inclusive/exclusive split is the
# only thing a model could not have guessed.
_SUFFIX_DOC = {
    "min": ">= value",
    "max": "<= value",
    "above": "> value",
    "below": "< value",
    "from": ">= value",
    "to": "<= value",
    "after": "> value",
    "before": "< value",
}


def _filter_lines(
    field: str,
    type_name: str,
    label: str,
    suffixes: tuple[str, ...] = (),
    *,
    bare: bool = True,
    example: str | None = None,
) -> str:
    """Render one FILTERS line per parameter of a range-filter family.

    One parameter per line, as ``  name (type) — doc``. That shape is not
    cosmetic: the voice/primary surface parses exactly this form out of the
    prose and attaches each doc to the matching JSON-schema property, so a
    family collapsed onto one line ("price_min / price_max — ...") documents
    nothing the model can see per-parameter. Keeping the generated form here
    also means the inclusive/exclusive wording cannot drift between the ~10
    tools that take these suffixes.

    ``bare=False`` for a family whose unsuffixed name is not a real parameter
    (``get_financial_ratios`` takes ticker_from/_to/_after/_before but no
    plain ``ticker``) — documenting a parameter that does not exist invites a
    call that gets rejected before it is sent.
    """
    lines = []
    if bare:
        suffix_example = f" Example: {example}" if example else ""
        lines.append(f"  {field} ({type_name}) — {label}, exact.{suffix_example}")
    for suffix in suffixes:
        lines.append(f"  {field}_{suffix} ({type_name}) — {_SUFFIX_DOC[suffix]}")
    return "".join(line + "\n" for line in lines)


_NUMERIC_BOUNDS = ("min", "max")
_NUMERIC_BOUNDS_ALL = ("min", "max", "above", "below")
_DATE_BOUNDS = ("from", "to")
_DATE_BOUNDS_ALL = ("from", "to", "after", "before")

_FILTERS_HEADER = (
    "FILTERS (all optional; each call returns one filtered result set — re-invoke the tool to change filter selection):\n"
)

# Shared by get_cash_flow_statements and get_income_statements, which take the
# identical 30-filter family over the same SEC statement rows.
_SEC_STATEMENT_FILTERS = (
    _FILTERS_HEADER
    + "  tickers (csv-str) — Ticker symbols to keep. Comma-separated. Example: \"AAPL,MSFT\"\n"
    "  tickers_any_of (csv-str) — Keep rows matching ANY of these tickers. Example: \"AAPL,MSFT\"\n"
    "  tickers_all_of (csv-str) — Keep rows matching ALL of these tickers. Example: \"AAPL,MSFT\"\n"
    "  ciks (csv-str) — SEC CIK identifiers to keep. Comma-separated.\n"
    + _filter_lines("cik", "str", "SEC CIK", _DATE_BOUNDS_ALL, example='"0000320193"')
    + _filter_lines("period_end", "str", "Period end, YYYY-MM-DD", _DATE_BOUNDS_ALL, example='"2025-06-28"')
    + _filter_lines("filing_date", "str", "Filing date, YYYY-MM-DD", _DATE_BOUNDS_ALL, example='"2025-08-01"')
    + _filter_lines("fiscal_year", "int", "Fiscal year", _NUMERIC_BOUNDS_ALL, example="2025")
    + _filter_lines("fiscal_quarter", "int", "Fiscal quarter 1-4", _NUMERIC_BOUNDS_ALL, example="3")
    + "  timeframe (str) — Reporting basis. Allowed: quarterly | annual. Example: \"annual\"\n"
    "  timeframe_any_of (csv-str) — Keep either reporting basis. Example: \"quarterly,annual\"\n"
    "  sort (str) — Field to sort the rows by.\n"
)

_RANGE_SUFFIX_GUIDE = (
    "RANGE FILTER SUFFIXES — the pairs below are NOT interchangeable:\n"
    "  field               exact match (field == value)\n"
    "  field_min, field_from       lower bound, INCLUSIVE (>= value)\n"
    "  field_max, field_to         upper bound, INCLUSIVE (<= value)\n"
    "  field_above, field_after    lower bound, EXCLUSIVE (> value)\n"
    "  field_below, field_before   upper bound, EXCLUSIVE (< value)\n"
    "_min/_max/_above/_below take numbers; _from/_to/_after/_before take dates "
    "(YYYY-MM-DD) and alphabetical ticker ranges.\n"
    "Default to the INCLUSIVE form unless the user excluded the boundary "
    "explicitly: \"P/E under 30\" is pe_ratio_max=30, \"more than $10\" is "
    "price_above=10. Send at most one lower and one upper bound per field — "
    "price_min and price_above on the same call contradict each other."
)


TOOL_REGISTRY: dict[str, dict] = {
    # ── tools_company.py ──────────────────────────────────────────────────
    "get_company_profile": {
        "title": "Get Company Profile",
        "description": (
            "Get company profile information: full description, business model, sector and HQ. For P/E, "
            "market cap or other ratios use get_company_metrics."
        ),
        "returns": ["Field", "Value"],
        "rules": _RULES_STANDARD,
        "tags": {"company", "read"},
    },
    "get_company_executives": {
        "title": "Get Company Executives",
        "description": (
            "Get company executives information.\n"
            "Titles (Position) are often missing ('-') and the list can lag leadership changes; 'Since' is "
            "not necessarily when the current title started. Never name who CURRENTLY holds a role from this "
            "table alone: if you name someone, add one sentence after the table saying the data may be out "
            "of date.\n"
            "\n"
            "FILTERS (all optional; each call returns one filtered result set — re-invoke the tool to change "
            "filter selection):\n"
            "  category (csv-str) — Position keyword substring on each executive's title. Case-insensitive "
            "CSV. Example: \"CEO,CFO\""
        ),
        "returns": ["Name", "Position", "Age", "Compensation", "Since"],
        "rules": _RULES_STANDARD,
        "tags": {"chart", "company", "read"},
    },
    "get_peer_companies": {
        "title": "Get Peer Companies",
        "description": (
            "Get the peer companies for a given symbol.\n"
            "Returns TICKER SYMBOLS ONLY — one column, no names, prices, market caps "
            "or changes. To compare the peers on any metric, take the symbols from "
            "here and pass them to get_equity_details or get_financial_ratios."
        ),
        "returns": ["Symbol"],
        "rules": _RULES_STANDARD,
        "tags": {"company", "read"},
    },
    "get_company_metrics": {
        "title": "Get Company Metrics",
        "description": (
            "Get company metrics as Metric/Value rows. metric is required: all, price, valuation, or margin. "
            "Quick ratios such as P/E, market cap, dividend yield, margins and ROE."
        ),
        "returns": ["Metric", "Value"],
        "rules": _RULES_STANDARD,
        "tags": {"chart", "company", "fundamental", "read"},
    },

    # ── tools_accounts.py ─────────────────────────────────────────────────
    "get_user_accounts": {
        "title": "Get Accounts",
        "description": (
            "Retrieve all user accounts. "
            "Access account balances, positions, and orders for comprehensive financial tracking.\n"
            "Return the json response as it is, do not add line break symbols or any other formatting."
            "\n"
            "ACCOUNT ID — CRITICAL: Each account has two identifiers. ALWAYS use "
            "`trading_account_id` as the `account_id` for every order, balance, "
            "position, and order-history tool. NEVER use `broker_account_id` — it is "
            "the downstream broker's reference and will be rejected. Accounts where "
            "`is_sim` is true are paper-trading accounts; `is_sim` false are real-money "
            "accounts — pick the one that matches the user's intent.\n"
            "\n"
            "FILTERS (all optional, applied client-side after fetch; omit to disable):\n"
            "  status (csv-str) — Account status. Case-insensitive CSV (e.g. OPEN | CLOSED). Example: \"OPEN\"\n"
            "  is_sim (bool) — Filter sim vs live accounts. true | false. Example: false"),
        "returns": [
            "trading_account_id", "broker_account_id", "status",
            "is_sim", "account_type", "account_class",
        ],
        "rules": _RULES_STANDARD,
        "tags": {"accounts", "read"},
    },
    "get_account_positions": {
        "title": "Get Account Positions",
        "description": (
            "Get positions for the current account.\n"
            "\n"
            "FILTERS (all optional, applied client-side after fetch; omit to disable):\n"
            "  side (str) — Position direction (derived from quantity sign). Allowed: LONG | SHORT. Example: "
            "\"LONG\"\n"
            "  symbol_contains (str) — Case-insensitive substring on symbol. Substring. Example: \"AAPL\"\n"
            "  min_value (float) — Lower bound on marketValue (USD). >= 0. Example: 1000\n"
            "  max_value (float) — Upper bound on marketValue (USD). >= 0. Example: 100000\n"
            "  sort_by (str) — Field name to sort by. Free-form payload field name. Example: \"marketValue\"\n"
            "  sort_order (str) — Sort direction. Allowed: asc | desc. Example: \"desc\"\n"
            "Zero-quantity rows are hidden."
        ),
        "returns": ["Symbol", "Instrument", "Quantity", "Avg Price", "Realized P/L", "Unrealized P/L", "Daily P/L", "Market Value"],
        "rules": _RULES_WITH_ACCOUNT_ID,
        "tags": {"account-scoped", "accounts", "read", "realtime"},
    },
    "get_account_balances": {
        "title": "Get Account Balances",
        "description": "Get balances for the current account.",
        "returns": ["Field", "Value"],
        "rules": _RULES_WITH_ACCOUNT_ID,
        "tags": {"account-scoped", "accounts", "read", "realtime"},
    },
    "get_account_orders": {
        "title": "Get Open and Recent Orders",
        "description": (
            "Get active orders for the given account (open orders + today's terminal activity).\n"
            "Paginated via an opaque int64 cursor: pass `next_page` from the previous response back in as "
            "`cursor`. `next_page=None` means exhausted. Cursors are NOT interchangeable with "
            "get_account_orders_history. Re-invoke with new arguments to change a filter; never derive "
            "filtered results from an earlier payload.\n"
            "\n"
            "FILTERS (all optional; each call returns one filtered result set — re-invoke the tool to change "
            "filter selection):\n"
            "  limit (int) — Page size of the returned list (default 50, max 500), applied AFTER the filters "
            "below. Example: 50\n"
            "  status (csv-str) — Order state. Allowed: NEW | OPEN | PARTIALLY_FILLED | FILLED | REPLACED | "
            "CANCELED | REJECTED | EXPIRED. \"OPEN\" is a group covering everything still working (NEW, "
            "PENDING_NEW, OPEN, PARTIALLY_FILLED, REPLACED) — use it when polling for live orders. Example: "
            "\"OPEN\"\n"
            "  side (str) — Trade direction. Allowed: BUY | SELL. Example: \"BUY\"\n"
            "  order_type (csv-str) — Order class. Allowed: MARKET | LIMIT | STOP | STOP_LIMIT. Example: "
            "\"LIMIT,STOP_LIMIT\"\n"
            "  symbol_contains (str) — Case-insensitive substring on the row's ticker. Substring. Example: "
            "\"AAPL\""
        ),
        "returns": ["Symbol", "Side", "Type", "Status", "TIF", "Qty", "Filled", "Leaves", "Price", "Avg Price", "Legs", "Created", "Text"],
        "rules": _RULES_WITH_ACCOUNT_ID,
        "tags": {"account-scoped", "accounts", "paginated", "read", "realtime"},
    },
    "get_account_orders_history": {
        "title": "Get Order History",
        "description": (
            "Get historical orders (DB-only, date-range) for the given account.\n"
            "For OPEN / PENDING_NEW / today-only intents prefer get_account_orders.\n"
            "\n"
            "MAX WINDOW: 90 DAYS. The server rejects requests where `(to_date - from_date) > 90 days` with a "
            "400 error. You MUST ensure the window is <= 90 days BEFORE calling this tool:\n"
            "  - Always pass an explicit `to_date` when `from_date` is more than ~85 days     in the past — "
            "omitting `to_date` defaults to NOW server-side, which will     blow the cap.\n"
            "  - If the user asks for a longer range, page through it 90 days at a time     and combine the "
            "results yourself.\n"
            "\n"
            "`from_date` is required (`YYYY-MM-DD` or RFC3339). `to_date` is optional (`YYYY-MM-DD` or "
            "RFC3339); when omitted, defaults to NOW server-side. Date-only inputs are anchored to the day's "
            "bounds in UTC: `from_date` to 00:00:00Z, `to_date` to 23:59:59Z, so the window is inclusive of "
            "both endpoints.\n"
            "\n"
            "SUPERSEDED and failed-flag rows are excluded server-side. `exclude_today=true` omits today's "
            "activity (already covered by `get_account_orders`). Paginated via opaque int64 cursor — pass "
            "`next_page` back in as `cursor`. Cursors are NOT interchangeable with `get_account_orders`. "
            "Re-invoke with new arguments to change a filter; never derive filtered results from an earlier "
            "payload.\n"
            "\n"
            "FILTERS (all optional; each call returns one filtered result set — re-invoke the tool to change "
            "filter selection):\n"
            "  status (csv-str) — Order state. Allowed: FILLED | CANCELED | REJECTED | EXPIRED | "
            "PARTIALLY_FILLED. Example: \"FILLED\"\n"
            "  side (str) — Trade direction. Allowed: BUY | SELL. Example: \"SELL\"\n"
            "  order_type (csv-str) — Order class. Allowed: MARKET | LIMIT | STOP | STOP_LIMIT. Example: "
            "\"MARKET\"\n"
            "  symbol_contains (str) — Case-insensitive substring on the ticker. Substring. Example: \"TSLA\"\n"
            "  min_value (float) — Lower bound on order notional (qty x price, USD). >= 0. Example: 1000\n"
            "  max_value (float) — Upper bound on order notional (USD). >= 0. Example: 50000"
        ),
        "returns": ["Symbol", "Side", "Type", "Status", "TIF", "Qty", "Filled", "Leaves", "Price", "Avg Price", "Legs", "Created", "Text"],
        "rules": _RULES_WITH_ACCOUNT_ID,
        "tags": {"account-scoped", "accounts", "historical", "paginated", "read"},
    },

    # ── tools_options.py ──────────────────────────────────────────────────
    "get_options_chain": {
        "title": "Get Options Chain",
        "description": (
            "Get options chain snapshot for an underlying symbol with IV, delta, bid/ask, open interest, and "
            "volume. The table has no gamma, theta, vega or rho.\n"
            "\n"
            "A call without next returns one expiry, nearest the money first, with strikes within ±15% of "
            "spot. Default 100 rows (limit), cap 250. Without expiry_date it returns the nearest listed "
            "expiry; pass expiry_date to see another expiry, and use get_options_contracts for the full "
            "contract list of one expiry.\n"
            "Only fetch get_options_expiry_dates first when the user named a specific expiry month or week "
            "and you don't yet know the exact YYYY-MM-DD; otherwise call this tool directly with the filters "
            "below. Also asked as: 'Options IV'.\n"
            "\n"
            "FILTERS (all optional; each call returns one filtered result set — re-invoke the tool to change "
            "filter selection). When any filter is set, each call scans one upstream window of up to 250 "
            "contracts and returns EVERY match in that window — `limit` controls the page size only for "
            "unfiltered calls; continue with the `next` token either way:\n"
            "  contract_type (str) — Contract leg type. Allowed: call | put. Example: \"call\"\n"
            "  min_strike (float) — Lower bound on strike (USD). Range: >= 0. Example: 200\n"
            "  max_strike (float) — Upper bound on strike (USD). Range: >= 0. Example: 250\n"
            "  min_volume (int) — Lower bound on contract volume. Range: >= 0. Example: 1000"
        ),
        "returns": [
            "Contract", "Type", "Strike", "Expiry", "Bid", "Ask", "Midpoint",
            "Last Price", "Break Even", "IV", "Delta", "OI", "Volume",
            "Change %", "Underlying", "Underlying Price",
        ],
        "rules": _RULES_WITH_PAGINATION,
        "tags": {"chain", "options", "options-data", "read"},
    },
    "get_options_expiry_dates": {
        "title": "Get Options Expiry Dates",
        "description": (
            "Get expiry dates for a specific options symbol.\n"
            "\n"
            "Use this ONLY when the user named a specific expiry month/week and you need to map it to a "
            "YYYY-MM-DD before calling another options tool. For chain pricing, strike scans, or delta/IV — "
            "call get_options_chain directly; it already handles all expiries by default."
        ),
        "returns": ["Expiry Date"],
        "rules": _RULES_STANDARD,
        "tags": {"options", "options-data", "read"},
    },
    "get_options_contracts": {
        "title": "Get Options Contracts",
        "description": (
            "Get options contracts (calls and puts) for a specific symbol.\n"
            "The date parameter is a required expiry date in YYYY-MM-DD format; pass it directly when known. "
            "For the contract universe across expiries use get_options_chain without expiry_date. Only fetch "
            "get_options_expiry_dates first when the user named a month/week you need to disambiguate to a "
            "YYYY-MM-DD.\n"
            "\n"
            "Use this tool when you need individual contract symbols (e.g., O:AAPL250418C00200000) for "
            "get_options_open_close, get_options_trades, get_options_last_trade, or get_options_quotes. For "
            "a chain snapshot with IV/delta, use get_options_chain instead — it returns richer per-contract "
            "data.\n"
            "\n"
            "FILTERS (all optional; each call returns one filtered result set — re-invoke the tool to change "
            "filter selection):\n"
            "  contract_type (str) — Contract leg type. Allowed: call | put. Example: \"call\"\n"
            "  min_strike (float) — Lower bound on strike (USD). >= 0. Example: 200\n"
            "  max_strike (float) — Upper bound on strike (USD). >= 0. Example: 250"
        ),
        "returns": ["Contract Symbol", "Strike Price"],
        "rules": _RULES_STANDARD,
        "tags": {"options", "options-data", "read"},
    },
    "get_options_open_close": {
        "title": "Get Options Daily Open and Close",
        "description": (
            "Pass the full OCC contract symbol as ticker (e.g., O:AAPL250418C00200000). If already known, "
            "call this tool directly; use get_options_contracts only when you need to discover the "
            "identifier for a specific expiry.\n"
            "\n"
            "Retrieve detailed opening and closing prices for specific option contracts on a given date.\n"
            "Calculate intraday option price changes and volatility."
        ),
        "returns": ["Open", "High", "Low", "Close", "Volume", "After Hours", "Pre Market"],
        "rules": _RULES_STANDARD,
        "tags": {"historical", "options", "options-data", "read"},
    },
    "get_options_previous_day": {
        "title": "Get Options Previous Day",
        "description": (
            "Retrieve detailed previous day data for specific option contracts, including open, high, low, "
            "close, volume, VWAP and transaction count. The bar date is shown when the feed sends one.\n"
            "Analyze daily price movements and volatility patterns."
        ),
        "returns": ["Open", "High", "Low", "Close", "Volume", "VWAP", "Transactions"],
        "rules": _RULES_STANDARD,
        "tags": {"historical", "options", "options-data", "read"},
    },
    "get_options_activity": {
        "title": "Get Market-Wide Options Activity",
        "description": (
            "Retrieve unusual options activity including high volume trades, "
            "large block transactions, and notable put/call ratios. "
            "Identify smart money positioning and potential catalysts."
            "\n"
            "FILTERS (all optional, applied client-side after fetch; omit to disable):\n"
            "  symbols (csv-str) — Underlying tickers to keep. Comma-separated. Example: \"AAPL,TSLA\"\n"
            "  contract_type (str) — Contract leg type. Allowed: call | put. Example: \"call\"\n"
            "  min_value (float) — Lower bound on trade notional (USD). >= 0. Example: 100000"),
        "returns": [
            "Time", "Ticker", "Sentiment", "Put/Call", "Strike", "Price",
            "Size", "Cost Basis", "Expiry", "Type", "Description",
        ],
        "rules": _RULES_STANDARD,
        "tags": {"chart", "options", "options-data", "read", "sentiment"},
    },
    "get_options_trades": {
        "title": "Get Options Trades",
        "description": (
            "Pass the full OCC contract symbol as ticker (e.g., O:AAPL250418C00200000). If already known, "
            "call this tool directly; use get_options_contracts only when you need to discover the "
            "identifier for a specific expiry.\n"
            "Get tick-level trade data for options contracts with precise timestamps.\n"
            "Includes trade conditions, exchange information, and participant timestamps.\n"
            "FILTERS (all optional; each call returns one filtered result set — re-invoke the tool to change "
            "filter selection):\n"
            "  timestamp (str) — Trade timestamp, exact. Example: \"2025-04-18\"\n"
            "  timestamp_from (str) — >= value\n"
            "  timestamp_to (str) — <= value\n"
            "  timestamp_after (str) — > value\n"
            "  timestamp_before (str) — < value\n"
            "  order (str) — Sort direction, asc or desc.\n"
            "  sort (str) — Field to sort the rows by.\n"
            "  limit (int) — Maximum rows to return.\n"
            "  next (str) — Pagination cursor returned by the previous page.\n"
            "  side (str) — Trade direction. Allowed: BUY | SELL. Example: \"BUY\"\n"
            "  min_value (float) — Lower bound on trade notional in USD, inclusive. Example: 1000\n"
            "\n"
            "RANGE FILTER SUFFIXES — the pairs below are NOT interchangeable:\n"
            "  field               exact match (field == value)\n"
            "  field_min, field_from       lower bound, INCLUSIVE (>= value)\n"
            "  field_max, field_to         upper bound, INCLUSIVE (<= value)\n"
            "  field_above, field_after    lower bound, EXCLUSIVE (> value)\n"
            "  field_below, field_before   upper bound, EXCLUSIVE (< value)\n"
            "_min/_max/_above/_below take numbers; _from/_to/_after/_before take dates (YYYY-MM-DD) and "
            "alphabetical ticker ranges.\n"
            "Default to the INCLUSIVE form unless the user excluded the boundary explicitly: \"P/E under 30\" "
            "is pe_ratio_max=30, \"more than $10\" is price_above=10. Send at most one lower and one upper "
            "bound per field — price_min and price_above on the same call contradict each other."
        ),
        "returns": [
            "Price", "Size", "Exchange", "SIP Timestamp",
            "Participant Timestamp", "Conditions",
        ],
        "rules": _RULES_STANDARD,
        "tags": {"chart", "options", "options-data", "paginated", "read"},
    },
    "get_options_last_trade": {
        "title": "Get Last Options Trade",
        "description": (
            "Get the most recent trade for an options contract.\n"
            "Provides the latest executed options trade with price, size, and timestamp.\n"
            "The ticker must be a full OCC contract symbol (e.g., O:AAPL250418C00200000). If already known, "
            "call directly; use get_options_contracts only when you need to discover the identifier for a "
            "specific expiry."
        ),
        "returns": ["Price", "Size", "Exchange", "Timestamp", "Conditions"],
        "rules": _RULES_STANDARD,
        "tags": {"options", "options-data", "read", "realtime"},
    },
    "get_options_quotes": {
        "title": "Get Options Quote Tape",
        "description": (
            "Get the quote tape for one options contract: bid and ask prices, sizes, and the exchange on "
            "each side, tick by tick.\n"
            "Rows come back newest first within the window; table.metadata.asOf is the newest quote date.\n"
            "Track bid-ask spreads and historical quote changes for options.\n"
            "NO GREEKS — /v1/options/quotes carries no delta, gamma, theta, vega or implied volatility. For "
            "delta and IV call get_options_snapshot_chain or get_options_chain instead.\n"
            "The ticker must be a full OCC contract symbol (e.g., O:AAPL250418C00200000). If already known, "
            "call directly; use get_options_contracts only when you need to discover the identifier for a "
            "specific expiry.\n"
            "\n"
            "FILTERS (all optional; each call returns one filtered result set — re-invoke the tool to change "
            "filter selection):\n"
            "  timestamp (str) — Quote timestamp, exact. Example: \"2025-04-18\"\n"
            "  timestamp_from (str) — >= value\n"
            "  timestamp_to (str) — <= value\n"
            "  timestamp_after (str) — > value\n"
            "  timestamp_before (str) — < value\n"
            "  order (str) — Sort direction, asc or desc.\n"
            "  sort (str) — Field to sort the rows by.\n"
            "  limit (int) — Maximum rows to return.\n"
            "  next (str) — Pagination cursor returned by the previous page.\n"
            "\n"
            "RANGE FILTER SUFFIXES — the pairs below are NOT interchangeable:\n"
            "  field               exact match (field == value)\n"
            "  field_min, field_from       lower bound, INCLUSIVE (>= value)\n"
            "  field_max, field_to         upper bound, INCLUSIVE (<= value)\n"
            "  field_above, field_after    lower bound, EXCLUSIVE (> value)\n"
            "  field_below, field_before   upper bound, EXCLUSIVE (< value)\n"
            "_min/_max/_above/_below take numbers; _from/_to/_after/_before take dates (YYYY-MM-DD) and "
            "alphabetical ticker ranges.\n"
            "Default to the INCLUSIVE form unless the user excluded the boundary explicitly: \"P/E under 30\" "
            "is pe_ratio_max=30, \"more than $10\" is price_above=10. Send at most one lower and one upper "
            "bound per field — price_min and price_above on the same call contradict each other."
        ),
        "returns": ["Bid Price", "Bid Size", "Ask Price", "Ask Size", "Timestamp"],
        "rules": _RULES_STANDARD,
        "tags": {"options", "options-data", "paginated", "read"},
    },
    "get_options_unusual_activity": {
        "title": "Get Unusual Options Activity",
        "description": (
            "Retrieve unusual options activity for a specific symbol.\n"
            "\n"
            "Returns high-volume trades, large block transactions, and notable\n"
            "put/call activity for the given ticker. This is symbol-specific — for\n"
            "market-wide unusual activity use get_options_activity instead. Index symbols (SPX, NDX, RUT, "
            "DJX, VIX) are valid. Paginate with page and say which page you showed. Do not call "
            "search_symbols or get_options_activity when a symbol is named. Also asked as: 'Smart Money', "
            "'Whale Activity', 'Options Flow'.\n"
            "FILTERS (all optional; each call returns one filtered result set — re-invoke the tool to change "
            "filter selection):\n"
            "  contract_type (str) — Contract leg type. Allowed: call | put. Example: \"call\"\n"
            "  sentiment (csv-str) — Trade sentiment. Allowed: BULLISH | BEARISH | NEUTRAL. Example: "
            "\"BULLISH\"\n"
            "  min_value (float) — Lower bound on trade notional (USD). >= 0. Example: 100000"
        ),
        "returns": [
            "Timestamp", "Contract", "Type", "Sentiment", "Size",
            "Avg Price", "Total Value", "Bid", "Ask", "Underlying Price",
        ],
        "rules": _RULES_CHART_HINTS,
        "tags": {"chart", "options", "options-data", "read", "sentiment"},
    },

    "get_options_snapshot_chain": {
        "title": "Get Filtered Options Chain",
        "description": (
            "Retrieve real-time snapshot data for all option contracts of an underlying asset, with optional "
            "filtering by strike price, expiration date, and contract type.\n"
            "\n"
            "Supports range filters (greater than, less than, etc.) for strike prices and expiration dates. "
            "Returns bid/ask, last trade, break-even, fair market value, delta, open interest, and day stats "
            "for each contract. It has no gamma, theta, vega or rho.\n"
            "Returned Contract symbols are Polygon-style with an 'O:' prefix (e.g. O:SPY260731C00734000); "
            "order tools accept them as-is (the prefix is stripped automatically)."
        ),
        "returns": [
            "Contract", "Type", "Strike", "Expiry", "Bid", "Ask", "Midpoint",
            "Last Price", "Break Even", "FMV", "Delta", "OI", "Volume",
            "Day Change %", "VWAP", "Underlying", "Underlying Price",
        ],
        "rules": _RULES_CHART_HINTS,
        "tags": {"chain", "options", "options-data", "read"},
    },

    "get_volatility_surface": {
        "title": "Get Volatility Surface Chart",
        "description": (
            "Build and return a pre-rendered 3D implied volatility surface chart for an underlying symbol.\n"
            "\n"
            "Handles all data fetching internally: expiry dates, contracts, IV data across multiple "
            "expiries. The user is shown a 3D surface chart. The result carries summary statistics for it.\n"
            "\n"
            "Use this instead of calling get_options_chain multiple times to build a volatility surface. One "
            "call does everything.\n"
            "\n"
            "Only 2D (get_iv_smile) and 3D views exist: for other dimensions such as 4D, say so and offer "
            "those two.\n"
            "\n"
            "EXPIRIES: by default it takes the listed expiry nearest each of the first num_expiries DTE "
            "targets 3, 7, 14, 30, 60, 90, 120, 180, 270, 365, 545, so the default 7 reaches ~120 DTE and "
            "~545 DTE needs num_expiries=11. For LEAPS or any far horizon pass max_dte (e.g. 900): the "
            "targets then run geometrically from 3 to min(max_dte, furthest listed DTE). To pick exact dates "
            "pass expiries: 2 to 12 listed YYYY-MM-DD dates, comma-separated (an unlisted date returns an "
            "error naming the nearest listed ones). Pass strike to add summary.term_structure_at_strike, the "
            "IV per expiry at the listed strike nearest it (summary.term_structure_strike names that "
            "strike). summary.expiry_selection reports the rule, the listed expiries and furthest listed "
            "DTE, the expiries chosen, and the expiry rows and strike columns dropped for low coverage."
        ),
        "returns": ["3D Surface Chart", "Summary Statistics"],
        "rules": (
            "DATA HANDLING GUIDANCE (chart tool — the chart is already shown):\n"
            "1. This tool returns a pre-built 3D surface chart that the frontend renders directly.\n"
            "2. Do NOT output any viz-json block — the chart is already displayed to the user.\n"
            "3. Use the summary data provided to give 2-3 sentences of analysis about:\n"
            "   - IV skew direction and what it implies about market sentiment\n"
            "   - Term structure shape and what it suggests about expected volatility\n"
            "   - Notable features (high IV areas, data quality)\n"
            "4. NEVER fabricate IV values — only reference data from the summary."
        ),
        "tags": {"chart", "options", "options-data", "read"},
    },

    "get_iv_smile": {
        "title": "Get Volatility Smile Chart",
        "description": (
            "Build and return a pre-rendered 2D implied volatility smile chart for a single expiry date.\n"
            "\n"
            "Shows how IV varies across strike prices — the classic 'smile' or 'skew' shape. Defaults to "
            "near-term (~30 DTE) if no expiry specified. An expiry_date that is not listed also falls back "
            "to ~30 DTE, and the result names the substitution. Returns call and put IV curves when no "
            "contract_type is given.\n"
            "\n"
            "Use this for IV smile, IV skew, or 2D volatility charts. Use get_volatility_surface for "
            "multi-expiry 3D surface analysis."
        ),
        "returns": ["2D IV Smile Chart", "Summary Statistics"],
        "rules": (
            "DATA HANDLING GUIDANCE (chart tool — the chart is already shown):\n"
            "1. This tool returns a pre-built 2D IV smile chart that the frontend renders directly.\n"
            "2. Do NOT output any viz-json block — the chart is already displayed to the user.\n"
            "3. Use the summary data provided to give 2-3 sentences of analysis about:\n"
            "   - Smile shape and skew direction (negative = puts priced higher)\n"
            "   - ATM IV level and what it implies about near-term expected move\n"
            "   - Notable features (steep wings, flat center, put/call IV differential)\n"
            "4. NEVER fabricate IV values — only reference data from the summary."
        ),
        "tags": {"chart", "options", "options-data", "read"},
    },

    # ── tools_stocks.py ───────────────────────────────────────────────────
    "get_stocks_aggregates": {
        "title": "Get Custom Interval Price Bars",
        "description": (
            "Get aggregate bars for a stock over a time range with customizable time spans (second, minute, "
            "hour, day, week, month, quarter, year).\n"
            "Use output_type=2 for a price chart with VWAP drawn from this result, in the chart_type you "
            "pass (candlestick by default). Use only for custom multipliers (e.g. 2-day or 3-week bars); "
            "get_historical_bars is the default, and never call both for the same stock and range. Pass "
            "from_date and to_date as YYYY-MM-DD exactly as requested: no shifting, rounding, buffering or "
            "Unix timestamps.\n"
            "FILTERS (all optional; each call returns one filtered result set — re-invoke the tool to change "
            "filter selection):\n"
            "  min_volume (int) — Drop bars below this volume threshold. >= 0. Example: 1000000"
        ),
        "returns": ["Date", "Open", "High", "Low", "Close", "Volume", "VWAP", "Trades"],
        "rules": _RULES_STANDARD,
        "tags": {"chart", "historical", "paginated", "read", "stocks"},
    },
    "get_stocks_open_close": {
        "title": "Get Daily Open and Close",
        "description": (
            "Get the open, close and afterhours prices of a stock on a specific date.\n"
            "Includes pre-market and after-hours data for comprehensive daily trading information."
        ),
        "returns": ["Field", "Value"],
        "rules": _RULES_STANDARD,
        "tags": {"historical", "read", "stocks"},
    },
    "get_stocks_previous_day": {
        "title": "Get Previous Day Prices",
        "description": (
            "Get the previous day's OHLCV (Open, High, Low, Close, Volume) data for a stock. "
            "Quick access to yesterday's trading information."
        ),
        "returns": ["Field", "Value"],
        "rules": _RULES_STANDARD,
        "tags": {"historical", "read", "stocks"},
    },
    "get_stocks_unified_snapshot": {
        "title": "Get Multi-Asset Snapshot",
        "description": (
            "Get unified snapshots across multiple asset classes (stocks, options) in a single request.\n"
            "Use type='stocks' for stock snapshots with FMV, session, and quote data.\n"
            "Use type='options' for options snapshots with delta, IV, break-even, and contract details.\n"
            "Supports pagination via the 'next' token and ticker range filters.\n"
            "FILTERS (all optional; each call returns one filtered result set — re-invoke the tool to change "
            "filter selection):\n"
            "  tickers_any_of (csv-str) — Ticker symbols to keep. Comma-separated. Example: \"AAPL,MSFT\"\n"
            "  ticker (str) — Ticker, alphabetical, exact. Example: \"AAPL\"\n"
            "  ticker_from (str) — >= value\n"
            "  ticker_to (str) — <= value\n"
            "  ticker_after (str) — > value\n"
            "  ticker_before (str) — < value\n"
            "  order (str) — Sort direction, asc or desc.\n"
            "  sort (str) — Field to sort the rows by.\n"
            "  limit (int) — Maximum rows to return.\n"
            "  next (str) — Pagination cursor returned by the previous page.\n"
            "  min_price (float) — Lower bound on last price (USD). >= 0. Example: 10\n"
            "  max_price (float) — Upper bound on last price (USD). >= 0. Example: 1000\n"
            "  min_volume (int) — Lower bound on session volume. >= 0. Example: 100000\n"
            "  min_change_pct (float) — Lower bound on % change. Signed. Example: 5\n"
            "  max_change_pct (float) — Upper bound on % change. Signed. Example: 20\n"
            "The min_*/max_* filters above are inclusive bounds applied to the fetched rows. The ticker_* "
            "range filters follow RANGE FILTER SUFFIXES below.\n"
            "\n"
            "RANGE FILTER SUFFIXES — the pairs below are NOT interchangeable:\n"
            "  field               exact match (field == value)\n"
            "  field_min, field_from       lower bound, INCLUSIVE (>= value)\n"
            "  field_max, field_to         upper bound, INCLUSIVE (<= value)\n"
            "  field_above, field_after    lower bound, EXCLUSIVE (> value)\n"
            "  field_below, field_before   upper bound, EXCLUSIVE (< value)\n"
            "_min/_max/_above/_below take numbers; _from/_to/_after/_before take dates (YYYY-MM-DD) and "
            "alphabetical ticker ranges.\n"
            "Default to the INCLUSIVE form unless the user excluded the boundary explicitly: \"P/E under 30\" "
            "is pe_ratio_max=30, \"more than $10\" is price_above=10. Send at most one lower and one upper "
            "bound per field — price_min and price_above on the same call contradict each other."
        ),
        "returns": [
            "Stocks: Ticker, Name, FMV, Last Price, Bid, Ask, Spread, Change, Change %, Volume, Prev Close, Market Status",
            "Options: Contract, Type, Strike, Expiry, Bid, Ask, Midpoint, Last Price, Break Even, IV, Delta, OI, Volume, Change %, Underlying, Underlying Price",
        ],
        "rules": _RULES_STANDARD,
        "tags": {"paginated", "read", "realtime", "snapshot", "stocks"},
    },
    "get_stocks_last_quote": {
        "title": "Get Best Bid and Offer",
        "description": (
            "Get the most recent NBBO (National Best Bid and Offer) quote for a stock. "
            "Returns current bid and ask prices with sizes and exchange information."
        ),
        "returns": ["Field", "Value"],
        "rules": _RULES_STANDARD,
        "tags": {"read", "realtime", "stocks"},
    },
    "get_stocks_grouped": {
        "title": "Get Daily Prices for All Stocks",
        "description": (
            "Get the daily open, high, low, and close (OHLC) for the entire stocks/equities "
            "markets on a specific date. Returns grouped daily bars for all traded stocks."
        ),
        "returns": ["Ticker", "Open", "High", "Low", "Close", "Volume", "VWAP", "Trades"],
        "rules": _RULES_STANDARD,
        "tags": {"historical", "paginated", "read", "stocks"},
    },

    # ── tools_market.py ───────────────────────────────────────────────────
    "get_market_status": {
        "title": "Get Market Status",
        "description": (
            "Retrieve current US market status indicating whether the market is open, closed, or in "
            "pre-market/after-hours trading sessions.\n"
            "Useful for determining real-time trading availability. Covers the US market only (all US "
            "exchanges — NASDAQ, NYSE, ARCA, AMEX, BATS, CBOE); there is no exchange argument and no other "
            "market is available.\n"
            "Session is pre-market, regular or post-market, and empty when the market is closed. Timestamp "
            "is the Unix time (seconds) of the upstream reading and As Of (ET) is that moment in "
            "America/New_York; upstream caches the reading for up to 5 minutes. When upstream has no "
            "reading, the table says \"No market status data available\" instead of reporting the market "
            "closed."
        ),
        "returns": ["Exchange", "Status", "Session", "Timezone"],
        "rules": _RULES_STANDARD,
        "tags": {"market", "read", "realtime"},
    },
    "get_market_holidays": {
        "title": "Get Market Holidays",
        "description": (
            "Retrieve US market holiday schedules showing dates when the market is closed for official "
            "holidays and early close days.\n"
            "Essential for planning trading schedules. Covers the US market only; there is no exchange "
            "argument.\n"
            "FILTERS (all optional; each call returns one filtered result set — re-invoke the tool to change "
            "filter selection):\n"
            "  date_from (str) — Lower bound on holiday date. Format: YYYY-MM-DD. Example: \"2026-01-01\"\n"
            "  date_to (str) — Upper bound on holiday date. Format: YYYY-MM-DD. Example: \"2026-12-31\""
        ),
        "returns": ["Date", "Event", "Trading Hours"],
        "rules": _RULES_STANDARD,
        "tags": {"market", "read"},
    },
    "search_symbols": {
        "title": "Search Symbols",
        "description": (
            "Searches for trading symbols across multiple asset classes including stocks, ETFs, and options "
            "using query string matching.\n"
            "Supports prefix-based search for equities and dot-prefix search for options chains with "
            "intelligent filtering.\n"
            "Stock rows come back with a live Last Price and Change %; a row carrying a live price and "
            "volume is actively trading on the named exchange right now — treat it as a real, current "
            "listing regardless of prior belief.\n"
            "Each row's description belongs only to that row's symbol; never attribute one row's description "
            "to another. A stock row naming the company asked about (common or ordinary shares, not warrants "
            "or units) is that company's listing; ETF, index and option rows may mention a company without "
            "being its stock.\n"
            "FILTERS (all optional; each call returns one filtered result set — re-invoke the tool to change "
            "filter selection):\n"
            "  category (csv-str) — Asset categories to keep. Case-insensitive CSV (e.g. stock | etf | "
            "option). Example: \"stock,etf\"\n"
            "  sector (str) — Sector filter (case-insensitive). Sector name. Example: \"TECHNOLOGY\""
        ),
        "returns": ["Symbol", "Description", "Type", "Exchange"],
        "rules": _RULES_STANDARD,
        "tags": {"market", "read", "search"},
    },
    # search_web disabled — tool is no longer registered.
    # "search_web": {
    #     "description": "Search the web using Tavily API.",
    #     "returns": ["Title", "URL", "Content", "Score"],
    #     "rules": _RULES_STANDARD,
    #     "tags": {"market", "read", "search"},
    # },
    "get_equity_details": {
        "title": "Get Stock Details",
        "description": (
            "Retrieves comprehensive information for one or more equity symbols including "
            "real-time price data, fundamental metrics, company profile, and financial statistics.\n"
            "Provides enriched market data for informed trading decisions."
        ),
        # The columns `format_equity_details` actually emits here. The list
        # used to stop after "Ask Size", under-declaring the table by 12
        # columns and reading as though the tool returned none of the
        # fundamentals its own description promises.
        "returns": [
            "Symbol", "Name", "Last Price", "Change", "Open", "High", "Low",
            "Volume", "Market Cap", "P/E", "EPS (Diluted)", "52W High",
            "52W Low", "Bid", "Ask", "Spread", "Dividend",
        ],
        "rules": _RULES_STANDARD,
        "tags": {"market", "read", "realtime"},
    },
    "get_analyst_ratings": {
        "title": "Get Analyst Ratings",
        "description": (
            "Retrieve professional analyst ratings, price targets, and recommendation changes "
            "for stocks with advanced filtering options. "
            "Access consensus ratings, upgrades, downgrades, and analyst sentiment "
            "to inform investment decisions."
            "\n"
            "FILTERS (all optional, applied client-side after fetch; omit to disable):\n"
            "  status (csv-str) — Rating actions to keep. Allowed: UPGRADE | DOWNGRADE | INITIATE | MAINTAIN. Example: \"UPGRADE,DOWNGRADE\""),
        "returns": ["Date", "Ticker", "Name", "Action", "Rating", "PT Current", "PT Prior", "Analyst", "Analyst Name"],
        "rules": _RULES_STANDARD,
        "tags": {"analyst", "historical", "market", "paginated", "read"},
    },
    "get_market_breadth": {
        "title": "Get Market Breadth",
        "description": (
            "Retrieve market breadth: advancing and declining stocks, unchanged stocks, total symbols, and "
            "the advancer-to-decliner ratio.\n"
            "Assess overall market health and participation to validate trend strength and identify "
            "potential reversals."
        ),
        "returns": ["Advancers", "Decliners", "Unchanged", "Total Symbols", "Advancers %", "Decliners %", "A/D Ratio", "Timestamp"],
        "rules": _RULES_STANDARD,
        "tags": {"market", "read", "snapshot"},
    },
    "get_net_inflow": {
        "title": "Get Net Money Inflow",
        "description": (
            "Get net inflow data. Also asked as: 'Money Flow'.\n"
            "\n"
            "FILTERS (all optional; each call returns one filtered result set — re-invoke the tool to change "
            "filter selection):\n"
            "  sector (str) — Sector filter (case-insensitive equality). Sector name. Example: \"FINANCE\""
        ),
        "returns": ["NASDAQ Net Inflow", "NYSE Net Inflow", "NASDAQ Trade Count", "NYSE Trade Count", "Timestamp"],
        "rules": _RULES_STANDARD,
        "tags": {"market", "read", "snapshot"},
    },

    # ── tools_calendar.py ─────────────────────────────────────────────────
    "get_economics_calendar": {
        "title": "Get Economic Calendar",
        "description": (
            "Retrieve scheduled economic data releases including GDP, inflation reports, employment data, "
            "Fed announcements, and other macro indicators.\n"
            "Track high-impact economic events that drive market volatility and influence trading decisions.\n"
            "FILTERS (all optional; each call returns one filtered result set — re-invoke the tool to change "
            "filter selection):\n"
            "  importance (int) — Minimum importance score (1–5). Range: 1-5. Example: 4\n"
            "  category (csv-str) — Country / region filter. Case-insensitive CSV. Example: \"US,EU\""
        ),
        "returns": ["Date", "Time", "Event", "Country", "Importance", "Previous", "Forecast", "Reference", "Source"],
        "rules": _RULES_STANDARD,
        "tags": {"calendar", "events", "read"},
    },
    "get_historical_economic_indicator": {
        "title": "Get Economic Indicator History",
        "description": (
            "Retrieve historical time-series data for economic indicators such as unemployment rates, "
            "inflation metrics, GDP growth, and other macro variables.\n"
            "Analyze long-term economic trends and correlations with market performance.\n"
            "Rows come back oldest first, the order charts need. Check the date of the last row before you "
            "state the latest value.\n"
            "Common symbols: USURTOT (US unemployment rate), USAGDPCP (US GDP), USCPIYOY (US inflation rate).\n"
            "FILTERS (all optional; each call returns one filtered result set — re-invoke the tool to change "
            "filter selection):\n"
            "  date_from (str) — Lower bound on observation date. Format: YYYY-MM-DD. Example: \"2025-01-01\"\n"
            "  date_to (str) — Upper bound on observation date. Format: YYYY-MM-DD. Example: \"2025-12-31\""
        ),
        "returns": ["Date", "Category", "Value", "Frequency"],
        "rules": _RULES_STANDARD,
        "tags": {"calendar", "events", "historical", "read"},
    },
    "get_earnings_calendar": {
        "title": "Get Earnings Calendar",
        "description": (
            "Retrieve upcoming and historical earnings announcement dates, expected EPS, revenue estimates, "
            "and confirmed reporting times.\n"
            "Filter by date range or specific symbols to track quarterly earnings releases and plan trades "
            "around volatility events.\n"
            "  importance (int) — Minimum importance score (1–5). Range: 1-5. Example: 4\n"
            "  sector (str) — Sector filter (case-insensitive equality). Sector name. Example: \"TECHNOLOGY\""
        ),
        "returns": [
            "Date", "Symbol", "Name", "Hour", "Quarter", "Year",
            "EPS Actual", "EPS Est", "EPS Surprise",
            "Revenue Actual", "Revenue Est", "Revenue Surprise",
            "Rating", "Price Target",
        ],
        "rules": _RULES_STANDARD,
        "tags": {"calendar", "events", "read"},
    },
    # The opening prose on this entry and on get_mergers_acquisitions_calendar
    # below had been exchanged: this tool described M&A announcements while
    # returning Phone / Intl Phone / Access Code / Webcast URL, and the M&A
    # tool described conference calls while returning Acquirer / Target / Deal
    # Type / Status and filtering on deal value and deal status. A model picks
    # a tool by reading its description, so "which acquisitions were announced"
    # landed here — and succeeded, returning dial-in details for a different
    # question. Only the prose moved; both column sets and the M&A filter block
    # were already on the right entries.
    "get_conference_calls_calendar": {
        "title": "Get Earnings Call Schedule",
        "description": (
            "Retrieve scheduled earnings conference call times, dial-in information, and webcast links for "
            "publicly traded companies.\n"
            "Access management commentary and Q&A sessions that provide deeper insights beyond earnings "
            "press releases."
        ),
        "returns": [
            "Date", "Start Time", "Ticker", "Name", "Exchange",
            "Phone", "Intl Phone", "Access Code", "Webcast URL",
        ],
        "rules": _RULES_STANDARD,
        "tags": {"calendar", "events", "paginated", "read"},
    },
    "get_mergers_acquisitions_calendar": {
        "title": "Get Mergers and Acquisitions",
        "description": (
            "Retrieve upcoming and historical merger and acquisition announcements with deal values, target "
            "companies, and transaction terms.\n"
            "Track M&A activity and consolidation trends.\n"
            "FILTERS (all optional; each call returns one filtered result set — re-invoke the tool to change "
            "filter selection):\n"
            "  status (csv-str) — Deal statuses to keep. Allowed: ANNOUNCED | PENDING | CLOSED. Example: "
            "\"ANNOUNCED,PENDING\"\n"
            "  min_value (float) — Lower bound on deal value (USD). >= 0. Example: 1000000000"
        ),
        "returns": [
            "Date", "Acquirer", "Acquirer Ticker", "Target", "Target Ticker",
            "Deal Type", "Status", "Currency", "Notes",
        ],
        "rules": _RULES_STANDARD,
        "tags": {"calendar", "events", "paginated", "read"},
    },

    # ── tools_economy.py ──────────────────────────────────────────────────
    "get_inflation": {
        "title": "Get CPI Index Levels",
        "description": (
            "Returns CPI index levels by month (columns Date and CPI), oldest first. Check the date of the "
            "last row before you state the latest value. It does not return a year-over-year rate. If the "
            "user asks for a rate, compute it from two rows twelve months apart and label it as a "
            "calculation. A row with no value is missing; say so.\n"
            "FILTERS (all optional; each call returns one filtered result set — re-invoke the tool to change "
            "filter selection):\n"
            "  date_from (str) — Lower bound on observation date. Format: YYYY-MM-DD. Example: \"2024-01-01\"\n"
            "  date_to (str) — Upper bound on observation date. Format: YYYY-MM-DD. Example: \"2025-12-31\""
        ),
        "returns": ["Date", "CPI"],
        "rules": _RULES_STANDARD,
        "tags": {"economy", "historical", "read"},
    },
    "get_inflation_expectations": {
        "title": "Get Inflation Expectations",
        "description": (
            "Retrieve market expectations for future inflation rates based on surveys and forecasts.\n"
            "Rows come back oldest first, the order charts need. Check the date of the last row before you "
            "state the latest value.\n"
            "Track anticipated economic trends and central bank policy implications.\n"
            "FILTERS (all optional; each call returns one filtered result set — re-invoke the tool to change "
            "filter selection):\n"
            "  date_from (str) — Lower bound on observation date. Format: YYYY-MM-DD. Example: \"2024-01-01\"\n"
            "  date_to (str) — Upper bound on observation date. Format: YYYY-MM-DD. Example: \"2025-12-31\""
        ),
        "returns": ["Date", "1-Year", "5-Year", "10-Year", "30-Year"],
        "rules": _RULES_STANDARD,
        "tags": {"economy", "historical", "read"},
    },
    "get_treasury_yields": {
        "title": "Get Treasury Yields",
        "description": (
            "Retrieve U.S. Treasury yields for the 1-year, 5-year and 10-year maturities by observation date.\n"
            "Rows come back newest first. If the result is truncated, say so before you state a latest value.\n"
            "With no date filter, the last 14 days are returned; pass date_from for older rows.\n"
            "Monitor risk-free rates and the short-to-long slope to assess market sentiment and economic "
            "conditions.\n"
            "ONLY THOSE THREE MATURITIES are returned. The 1-month, 3-month, 6-month, 2-, 3-, 7-, 20- and "
            "30-year points are NOT in this table — do not report them from this tool, and say the maturity "
            "is unavailable rather than substituting a neighbouring one.\n"
            "The result has three points, not a curve. Do not call it a yield curve and do not interpolate. "
            "Check the date of the latest row; the series can lag.\n"
            "\n"
            "FILTERS (all optional; each call returns one filtered result set — re-invoke the tool to change "
            "filter selection):\n"
            "  dates (csv-str) — Observation dates to keep, YYYY-MM-DD. Comma-separated.\n"
            "  date (str) — Observation date, YYYY-MM-DD, exact. Example: \"2025-01-02\"\n"
            "  date_from (str) — >= value\n"
            "  date_to (str) — <= value\n"
            "  date_after (str) — > value\n"
            "  date_before (str) — < value\n"
            "  limit (int) — Maximum rows to return.\n"
            "  sort (str) — Field to sort the rows by.\n"
            "\n"
            "RANGE FILTER SUFFIXES — the pairs below are NOT interchangeable:\n"
            "  field               exact match (field == value)\n"
            "  field_min, field_from       lower bound, INCLUSIVE (>= value)\n"
            "  field_max, field_to         upper bound, INCLUSIVE (<= value)\n"
            "  field_above, field_after    lower bound, EXCLUSIVE (> value)\n"
            "  field_below, field_before   upper bound, EXCLUSIVE (< value)\n"
            "_min/_max/_above/_below take numbers; _from/_to/_after/_before take dates (YYYY-MM-DD) and "
            "alphabetical ticker ranges.\n"
            "Default to the INCLUSIVE form unless the user excluded the boundary explicitly: \"P/E under 30\" "
            "is pe_ratio_max=30, \"more than $10\" is price_above=10. Send at most one lower and one upper "
            "bound per field — price_min and price_above on the same call contradict each other."
        ),
        "returns": ["Date", "1-Year Yield", "5-Year Yield", "10-Year Yield"],
        "rules": _RULES_STANDARD,
        "tags": {"economy", "historical", "read"},
    },

    # ── tools_ownership.py ────────────────────────────────────────────────
    "get_ownership_data": {
        "title": "Get Ownership Breakdown",
        "description": (
            "Retrieve detailed ownership structure showing percentage stakes held by institutional "
            "investors, insiders, and retail shareholders.\n"
            "Track major shareholder positions and ownership changes.\n"
            "FILTERS (all optional; each call returns one filtered result set — re-invoke the tool to change "
            "filter selection):\n"
            "  min_value (float) — Lower bound on position value (USD). >= 0. Example: 1000000\n"
            "  sort_by (str) — Field name to sort by. Free-form payload field name. Example: \"value\"\n"
            "  sort_order (str) — Sort direction. Allowed: asc | desc. Example: \"desc\""
        ),
        "returns": ["Name", "Shares", "Change", "Filing Date", "% of Shares"],
        "rules": _RULES_STANDARD,
        "tags": {"ownership", "read"},
    },
    "get_fund_ownership": {
        "title": "Get Fund Ownership",
        "description": (
            "Retrieve mutual fund and ETF ownership data showing which funds hold positions in a specific "
            "security and their holding amounts.\n"
            "Monitor institutional fund interest and concentration.\n"
            "FILTERS (all optional; each call returns one filtered result set — re-invoke the tool to change "
            "filter selection):\n"
            "  min_value (float) — Lower bound on position value (USD). >= 0. Example: 1000000\n"
            "  sort_by (str) — Field name to sort by. Free-form payload field name. Example: \"value\"\n"
            "  sort_order (str) — Sort direction. Allowed: asc | desc. Example: \"desc\""
        ),
        "returns": ["Fund Name", "Shares", "Change", "Filing Date", "% of Shares"],
        "rules": _RULES_STANDARD,
        "tags": {"ownership", "read"},
    },
    "get_insider_transactions": {
        "title": "Get Insider Transactions",
        "description": (
            "Retrieve insider trading activity including purchases, sales, and option exercises by company "
            "executives, directors, and major shareholders.\n"
            "Track insider sentiment and potential price signals.\n"
            "\n"
            "Results are paginated. Use page/page_size to navigate large result sets. Filter by "
            "transaction_date_from/transaction_date_to to narrow by trade date, or "
            "filing_date_from/filing_date_to to narrow by SEC filing date.\n"
            "FILTERS (all optional; each call returns one filtered result set — re-invoke the tool to change "
            "filter selection):\n"
            "  side (str) — Trade direction. Allowed: BUY | SELL. Example: \"SELL\"\n"
            "  min_value (float) — Lower bound on transaction value (USD). >= 0. Example: 100000\n"
            "  category (csv-str) — Officer / role keywords (case-insensitive substring on title). CSV. "
            "Example: \"CEO,CFO\""
        ),
        "returns": [
            "Name", "Transaction Date", "Code", "Shares",
            "Change", "Price", "Filing Date",
        ],
        "rules": _RULES_CHART_HINTS,
        "tags": {"historical", "ownership", "read"},
    },
    "get_institutional_portfolio": {
        "title": "Get Institutional Portfolio",
        "description": (
            "Retrieve complete portfolio holdings for a specific institutional investor using their CIK "
            "number. Company names are not accepted.\n"
            "Analyze investment strategies and position changes of major institutions.\n"
            "FILTERS (all optional; each call returns one filtered result set — re-invoke the tool to change "
            "filter selection):\n"
            "  min_value (float) — Lower bound on position value (USD). >= 0. Example: 1000000\n"
            "  cik (string) — SEC CIK of the 13F filer. Optional. When set, the symbol is not looked up. Company names are not accepted."
        ),
        "returns": ["Symbol", "Name", "Shares", "Change", "Value", "CUSIP"],
        "rules": _RULES_STANDARD,
        "tags": {"historical", "ownership", "read"},
    },
    "get_institutional_ownership": {
        "title": "Get Institutional Ownership",
        "description": (
            "Retrieve institutional ownership data for a specific security showing which institutions hold "
            "positions and their stake percentages.\n"
            "Useful for identifying smart money positioning and institutional investor sentiment.\n"
            "FILTERS (all optional; each call returns one filtered result set — re-invoke the tool to change "
            "filter selection):\n"
            "  min_value (float) — Lower bound on position value (USD). >= 0. Example: 1000000"
        ),
        "returns": ["Institution", "Symbol", "Shares", "Change", "Value", "CUSIP"],
        "rules": _RULES_STANDARD,
        "tags": {"historical", "ownership", "read"},
    },

    # ── tools_financials.py ───────────────────────────────────────────────
    "get_reported_financials": {
        "title": "Get As-Reported Financials",
        "description": (
            "Retrieve as-reported financial data directly from SEC filings without standardization or "
            "adjustments.\n"
            "Access raw XBRL data for detailed financial analysis and audit purposes.\n"
            "FILTERS (all optional; each call returns one filtered result set — re-invoke the tool to change "
            "filter selection):\n"
            "  category (csv-str) — Report periods. Allowed: annual | quarterly | ttm. Example: \"annual\""
        ),
        "returns": ["Item", "Value"],
        "rules": _RULES_STANDARD,
        "tags": {"financials", "fundamental", "historical", "read"},
    },
    "get_financial_statements": {
        "title": "Get Financial Statements",
        "description": (
            "Retrieve a standardized financial statement (income statement, balance sheet, or cash flow "
            "statement).\n"
            "Rows come back newest first. If the result is truncated, say so before you state a latest value.\n"
            "Essential for fundamental analysis and company valuation.\n"
            "\n"
            "Required: statement type and frequency.\n"
            "  statement (str) — Statement type. Allowed: ic (income statement) | bs (balance sheet) | cf "
            "(cash flow statement). Example: \"ic\"\n"
            "  freq (str) — Report period. Allowed: annual | quarterly. Example: \"quarterly\"\n"
            "\n"
            "Results are paginated: pass page (default 1) and page_size (default 50, max 100) to walk large "
            "statement series."
        ),
        "returns": [
            "Period", "Revenue", "Gross Income", "EBIT", "Net Income",
            "EPS (Diluted)", "R&D", "SG&A", "COGS",
        ],
        "rules": _RULES_STANDARD,
        "tags": {"financials", "fundamental", "historical", "read"},
    },
    "get_income_statements": {
        "title": "Get Income Statements",
        "description": (
            "Retrieve SEC income statement rows by filing period.\n"
            "Rows come back newest first; order=asc gives oldest first. table.metadata.asOf is the "
            "newest row's date. If table.metadata.truncated is true, say so before you state a latest value.\n"
            "Pull revenue, gross profit, operating income, EBITDA, net income, and "
            "EPS for a company across quarterly or annual filings for fundamental "
            "analysis. Also asked as: 'EPS History'.\n"
            "\n"
            + _SEC_STATEMENT_FILTERS
            + "  page (int) — Page number to return. Default 1.\n"
            "  limit (int) — Rows per page. Default 50, maximum 100.\n"
            "Paging is client-side, applied after the filters above.\n"
            "\n"
            + _RANGE_SUFFIX_GUIDE
        ),
        "returns": [
            "Ticker", "Period End", "Fiscal Year", "Quarter", "Timeframe",
            "Revenue", "Gross Profit", "Operating Income", "EBITDA",
            "Net Income", "EPS (Diluted)", "Filing Date",
        ],
        "rules": _RULES_STANDARD,
        "tags": {"financials", "fundamental", "historical", "read"},
    },
    "get_revenue_breakdown": {
        "title": "Get Revenue Breakdown",
        "description": (
            "Retrieve detailed revenue segmentation by product lines, geographic regions, and business units.\n"
            "Understand revenue composition and identify growth drivers.\n"
            "FILTERS (all optional; each call returns one filtered result set — re-invoke the tool to change "
            "filter selection):\n"
            "  category (csv-str) — Report periods. Allowed: annual | quarterly | ttm. Example: \"annual\""
        ),
        "returns": ["Segment", "Revenue", "% of Total"],
        "rules": _RULES_STANDARD,
        "tags": {"financials", "fundamental", "historical", "read"},
    },
    "get_financial_ratios": {
        "title": "Get Financial Ratios",
        "description": (
            "Retrieve calculated financial ratios including liquidity, profitability, leverage, and "
            "efficiency metrics.\n"
            "Compare company performance against industry standards.\n"
            "Returns a table only, with no chart: its columns mix units (dollars, ratios and percentages).\n"
            "\n"
            "FILTERS (all optional; each call returns one filtered result set — re-invoke the tool to change "
            "filter selection):\n"
            "  ticker (str) — Ticker, alphabetical, exact. Example: \"AAPL\"\n"
            "  ticker_from (str) — >= value\n"
            "  ticker_to (str) — <= value\n"
            "  ticker_after (str) — > value\n"
            "  ticker_before (str) — < value\n"
            "  cik (str) — SEC CIK identifier, exact match.\n"
            "  ciks (csv-str) — SEC CIK identifiers to keep. Comma-separated.\n"
            "  cik_from (str) — >= value\n"
            "  cik_to (str) — <= value\n"
            "  cik_after (str) — > value\n"
            "  cik_before (str) — < value\n"
            "  price (float) — Share price, USD, exact. Example: 150\n"
            "  price_min (float) — >= value\n"
            "  price_max (float) — <= value\n"
            "  price_above (float) — > value\n"
            "  price_below (float) — < value\n"
            "  average_volume (int) — Avg daily volume, exact. Example: 1000000\n"
            "  average_volume_min (int) — >= value\n"
            "  average_volume_max (int) — <= value\n"
            "  market_cap (float) — Market cap, USD, exact. Example: 1000000000\n"
            "  market_cap_min (float) — >= value\n"
            "  market_cap_max (float) — <= value\n"
            "  eps (float) — EPS, exact. Example: 1\n"
            "  eps_min (float) — >= value\n"
            "  eps_max (float) — <= value\n"
            "  pe_ratio (float) — P/E ratio, exact. Example: 30\n"
            "  pe_ratio_min (float) — >= value\n"
            "  pe_ratio_max (float) — <= value\n"
            "  pb_ratio (float) — P/B ratio, exact.\n"
            "  pb_ratio_min (float) — >= value\n"
            "  pb_ratio_max (float) — <= value\n"
            "  ps_ratio (float) — P/S ratio, exact.\n"
            "  ps_ratio_min (float) — >= value\n"
            "  ps_ratio_max (float) — <= value\n"
            "  pcf_ratio (float) — P/CF ratio, exact.\n"
            "  pcf_ratio_min (float) — >= value\n"
            "  pcf_ratio_max (float) — <= value\n"
            "  limit (int) — Maximum rows to return. Default 100.\n"
            "  sort (str) — Field to sort the rows by. Default \"ticker\".\n"
            "  next (str) — Pagination cursor returned by the previous page.\n"
            "\n"
            "RANGE FILTER SUFFIXES — the pairs below are NOT interchangeable:\n"
            "  field               exact match (field == value)\n"
            "  field_min, field_from       lower bound, INCLUSIVE (>= value)\n"
            "  field_max, field_to         upper bound, INCLUSIVE (<= value)\n"
            "  field_above, field_after    lower bound, EXCLUSIVE (> value)\n"
            "  field_below, field_before   upper bound, EXCLUSIVE (< value)\n"
            "_min/_max/_above/_below take numbers; _from/_to/_after/_before take dates (YYYY-MM-DD) and "
            "alphabetical ticker ranges.\n"
            "Default to the INCLUSIVE form unless the user excluded the boundary explicitly: \"P/E under 30\" "
            "is pe_ratio_max=30, \"more than $10\" is price_above=10. Send at most one lower and one upper "
            "bound per field — price_min and price_above on the same call contradict each other."
        ),
        "returns": [
            "Ticker", "Price", "P/E", "P/B", "P/S", "P/FCF",
            "EV/EBITDA", "ROA", "ROE", "D/E", "Current", "Div Yield",
        ],
        "rules": _RULES_STANDARD,
        "tags": {"financials", "fundamental", "historical", "read"},
    },
    "get_cash_flow_statements": {
        "title": "Get Cash Flow Statements",
        "description": (
            "Retrieve SEC cash flow statement rows by filing period.\n"
            "Rows come back newest first. If the result is truncated, say so before you state a latest value.\n"
            "Pull operating, investing, and financing cash flows for a company across quarterly or annual "
            "filings for fundamental analysis.\n"
            "\n"
            "FILTERS (all optional; each call returns one filtered result set — re-invoke the tool to change "
            "filter selection):\n"
            "  tickers (csv-str) — Ticker symbols to keep. Comma-separated. Example: \"AAPL,MSFT\"\n"
            "  tickers_any_of (csv-str) — Keep rows matching ANY of these tickers. Example: \"AAPL,MSFT\"\n"
            "  tickers_all_of (csv-str) — Keep rows matching ALL of these tickers. Example: \"AAPL,MSFT\"\n"
            "  ciks (csv-str) — SEC CIK identifiers to keep. Comma-separated.\n"
            "  cik (str) — SEC CIK, exact. Example: \"0000320193\"\n"
            "  cik_from (str) — >= value\n"
            "  cik_to (str) — <= value\n"
            "  cik_after (str) — > value\n"
            "  cik_before (str) — < value\n"
            "  period_end (str) — Period end, YYYY-MM-DD, exact. Example: \"2025-06-28\"\n"
            "  period_end_from (str) — >= value\n"
            "  period_end_to (str) — <= value\n"
            "  period_end_after (str) — > value\n"
            "  period_end_before (str) — < value\n"
            "  filing_date (str) — Filing date, YYYY-MM-DD, exact. Example: \"2025-08-01\"\n"
            "  filing_date_from (str) — >= value\n"
            "  filing_date_to (str) — <= value\n"
            "  filing_date_after (str) — > value\n"
            "  filing_date_before (str) — < value\n"
            "  fiscal_year (int) — Fiscal year, exact. Example: 2025\n"
            "  fiscal_year_min (int) — >= value\n"
            "  fiscal_year_max (int) — <= value\n"
            "  fiscal_year_above (int) — > value\n"
            "  fiscal_year_below (int) — < value\n"
            "  fiscal_quarter (int) — Fiscal quarter 1-4, exact. Example: 3\n"
            "  fiscal_quarter_min (int) — >= value\n"
            "  fiscal_quarter_max (int) — <= value\n"
            "  fiscal_quarter_above (int) — > value\n"
            "  fiscal_quarter_below (int) — < value\n"
            "  timeframe (str) — Reporting basis. Allowed: quarterly | annual. Example: \"annual\"\n"
            "  timeframe_any_of (csv-str) — Keep either reporting basis. Example: \"quarterly,annual\"\n"
            "  sort (str) — Field to sort the rows by.\n"
            "  limit (int) — Maximum rows to return.\n"
            "  next (str) — Pagination cursor returned by the previous page.\n"
            "\n"
            "RANGE FILTER SUFFIXES — the pairs below are NOT interchangeable:\n"
            "  field               exact match (field == value)\n"
            "  field_min, field_from       lower bound, INCLUSIVE (>= value)\n"
            "  field_max, field_to         upper bound, INCLUSIVE (<= value)\n"
            "  field_above, field_after    lower bound, EXCLUSIVE (> value)\n"
            "  field_below, field_before   upper bound, EXCLUSIVE (< value)\n"
            "_min/_max/_above/_below take numbers; _from/_to/_after/_before take dates (YYYY-MM-DD) and "
            "alphabetical ticker ranges.\n"
            "Default to the INCLUSIVE form unless the user excluded the boundary explicitly: \"P/E under 30\" "
            "is pe_ratio_max=30, \"more than $10\" is price_above=10. Send at most one lower and one upper "
            "bound per field — price_min and price_above on the same call contradict each other."
        ),
        "returns": [
            "Ticker", "Period End", "Fiscal Year", "Quarter", "Timeframe",
            "Net Income", "Operating CF", "Investing CF", "Financing CF",
            "Change in Cash", "Filing Date",
        ],
        "rules": _RULES_STANDARD,
        "tags": {"financials", "fundamental", "historical", "read"},
    },
    "get_short_interest": {
        "title": "Get Short Interest",
        "description": (
            "Retrieve short interest data showing the number of shares sold short and days to cover.\n"
            "Rows come back newest first. If the result is truncated, say so before you state a latest value.\n"
            "With no settlement_date filter, the last 120 days are returned.\n"
            "Identify heavily shorted stocks and potential squeeze opportunities.\n"
            "\n"
            "FILTERS (all optional; each call returns one filtered result set — re-invoke the tool to change "
            "filter selection):\n"
            "  ticker (str) — Ticker, alphabetical, exact. Example: \"AAPL\"\n"
            "  ticker_from (str) — >= value\n"
            "  ticker_to (str) — <= value\n"
            "  days_to_cover (float) — Days to cover, exact. Example: 5\n"
            "  days_to_cover_min (float) — >= value\n"
            "  days_to_cover_max (float) — <= value\n"
            "  settlement_date (str) — Settlement date, YYYY-MM-DD, exact. Example: \"2025-08-15\"\n"
            "  settlement_date_from (str) — >= value\n"
            "  settlement_date_to (str) — <= value\n"
            "  avg_daily_volume (int) — Avg daily volume, exact. Example: 1000000\n"
            "  avg_daily_volume_min (int) — >= value\n"
            "  avg_daily_volume_max (int) — <= value\n"
            "  limit (int) — Maximum rows to return.\n"
            "  sort (str) — Field to sort the rows by.\n"
            "  next (str) — Pagination cursor returned by the previous page.\n"
            "\n"
            "RANGE FILTER SUFFIXES — the pairs below are NOT interchangeable:\n"
            "  field               exact match (field == value)\n"
            "  field_min, field_from       lower bound, INCLUSIVE (>= value)\n"
            "  field_max, field_to         upper bound, INCLUSIVE (<= value)\n"
            "  field_above, field_after    lower bound, EXCLUSIVE (> value)\n"
            "  field_below, field_before   upper bound, EXCLUSIVE (< value)\n"
            "_min/_max/_above/_below take numbers; _from/_to/_after/_before take dates (YYYY-MM-DD) and "
            "alphabetical ticker ranges.\n"
            "Default to the INCLUSIVE form unless the user excluded the boundary explicitly: \"P/E under 30\" "
            "is pe_ratio_max=30, \"more than $10\" is price_above=10. Send at most one lower and one upper "
            "bound per field — price_min and price_above on the same call contradict each other."
        ),
        "returns": ["Ticker", "Settlement Date", "Short Interest", "Avg Daily Volume", "Days to Cover"],
        "rules": _RULES_STANDARD,
        "tags": {"financials", "historical", "read"},
    },
    "get_short_volume": {
        "title": "Get Short Volume",
        "description": (
            "Retrieve daily short sale volume and total trading volume for a specific ticker.\n"
            "Monitor short selling activity and market sentiment shifts.\n"
            "Rows come back newest first. If the result is truncated, say so before you state a latest value.\n"
            "With no date filter, the last 30 days are returned, or more when limit is above 20.\n"
            "\n"
            "FILTERS (all optional; each call returns one filtered result set — re-invoke the tool to change "
            "filter selection):\n"
            "  ticker (str) — Ticker, alphabetical, exact. Example: \"AAPL\"\n"
            "  ticker_from (str) — >= value\n"
            "  ticker_to (str) — <= value\n"
            "  dates (csv-str) — Trading dates to keep, YYYY-MM-DD. Comma-separated.\n"
            "  date (str) — Trading date, YYYY-MM-DD, exact. Example: \"2025-08-15\"\n"
            "  date_from (str) — >= value\n"
            "  date_to (str) — <= value\n"
            "  short_volume_ratio (float) — Short volume / total volume, exact. Example: 0.4\n"
            "  short_volume_ratio_min (float) — >= value\n"
            "  short_volume_ratio_max (float) — <= value\n"
            "  total_volume (int) — Total daily volume, exact. Example: 1000000\n"
            "  total_volume_min (int) — >= value\n"
            "  total_volume_max (int) — <= value\n"
            "  limit (int) — Maximum rows to return.\n"
            "  sort (str) — Field to sort the rows by.\n"
            "  next (str) — Pagination cursor returned by the previous page.\n"
            "\n"
            "RANGE FILTER SUFFIXES — the pairs below are NOT interchangeable:\n"
            "  field               exact match (field == value)\n"
            "  field_min, field_from       lower bound, INCLUSIVE (>= value)\n"
            "  field_max, field_to         upper bound, INCLUSIVE (<= value)\n"
            "  field_above, field_after    lower bound, EXCLUSIVE (> value)\n"
            "  field_below, field_before   upper bound, EXCLUSIVE (< value)\n"
            "_min/_max/_above/_below take numbers; _from/_to/_after/_before take dates (YYYY-MM-DD) and "
            "alphabetical ticker ranges.\n"
            "Default to the INCLUSIVE form unless the user excluded the boundary explicitly: \"P/E under 30\" "
            "is pe_ratio_max=30, \"more than $10\" is price_above=10. Send at most one lower and one upper "
            "bound per field — price_min and price_above on the same call contradict each other."
        ),
        "returns": ["Ticker", "Date", "Short Volume", "Total Volume", "Short Ratio %"],
        "rules": _RULES_STANDARD,
        "tags": {"financials", "historical", "read"},
    },

    # ── tools_filings.py ──────────────────────────────────────────────────
    "get_sec_filings": {
        "title": "Get SEC Filings",
        "description": (
            "Retrieve SEC filing documents (periodic reports, insider trades, ownership schedules, "
            "proxies, registrations, prospectuses, tender offers, and fund filings) with metadata and filing dates.\n"
            "Access official company disclosures for compliance and research.\n"
            "\n"
            "SEC FORM/SCHEDULE TYPES (pass the exact form string to the form filter; \"/A\" = amendment):\n"
            "  Financials & reports: 10-K, 10-K/A (annual) | 10-Q, 10-Q/A (quarterly) | 8-K, 8-K/A (current events; 8-K also covers bankruptcy items) | 6-K (foreign interim) | 20-F, 20-F/A (foreign annual) | 40-F (Canadian annual) | 11-K (employee stock plan)\n"
            "  Insider trading: 3 (initial ownership) | 4 (changes in ownership) | 5 (annual/deferred) | 144 (proposed sale of restricted stock)\n"
            "  Beneficial ownership (>5% stake): SC 13D (active, potential control intent) | SC 13G (passive/institutional short-form) | SC 13D/A, SC 13G/A (amendments). 13G filer types: qualified institutional investor (Rule 13d-1(b)), passive investor (13d-1(c), <20% no control intent), exempt investor (13d-1(d)); control intent shifts a filer from 13G to 13D.\n"
            "  Proxy & shareholder meetings: DEF 14A (definitive proxy — votes on directors, comp, mergers) | DEFA14A (additional proxy materials) | PRE 14A, PREC14A (preliminary / contested preliminary proxy) | DEF 14C, PRE 14C (information statement — action without proxy solicitation) | DEFM14A, PREM14A (merger proxy — definitive / preliminary)\n"
            "  Registration statements: S-1, S-1/A (IPO/general) | S-3, S-3ASR (shelf; ASR = automatic shelf) | S-4 (M&A/exchange) | S-8 (employee benefit plans) | F-1, F-3, F-4, F-10 (foreign-issuer equivalents)\n"
            "  Shelf & prospectus: 424B2, 424B3, 424B5 (individual prospectus forms under Rule 424(b); 424B5 = shelf takedown), also 424B1/424B4/424B7/424B8 and 424H | 497, 497K (fund prospectus / summary)\n"
            "  Tender offers & mergers: SC TO-I, SC TO-I/A (issuer tender offer) | SC TO-T, SC TO-T/A (third-party tender offer) | SC 14D9, SC 14D9/A (target's response/recommendation) | SC 13E3, SC 13E3/A (going-private)\n"
            "  Post-effective amendments: POS AM (post-effective amendment) | POSASR (post-effective automatic shelf amendment). Note: bankruptcy events are reported on a regular 8-K.\n"
            "  Funds & ETFs: N-CSR, N-CSRS (annual / semi-annual shareholder report) | N-CEN (annual census) | N-PORT-P (portfolio holdings) | N-PX (proxy voting record) | 485BPOS, 485APOS (fund registration post-effective amendments) | 497 (fund prospectus)\n"
            "Rule of thumb: 3/4/5 = insider trades; 13D/13G = who owns >5%; 14A/14C = what shareholders vote on or are informed about; TO/13E3/14D9 = tender offer, takeover, or going-private; S-/F-/424B = capital raises and registrations; N-* = fund/ETF disclosures.\n"
            "\n"
            "FILTERS (all optional; each call returns one filtered result set — re-invoke the tool to change filter selection):\n"
            "  form (str) — A SINGLE form/schedule type from the list above (case-insensitive), exactly as written (e.g. \"10-K\", \"SC 13G\", \"DEF 14A\"). Pass one form per call; to filter a different form, call the tool again. Do not pass a comma-separated list or a range.\n"
            "  access_number (str) — SEC access number to fetch one specific filing"),
        "returns": [
            "Form", "CIK", "Symbol", "Filed Date", "Accepted Date", "Filing URL",
        ],
        "rules": _RULES_STANDARD,
        "tags": {"filings", "historical", "read"},
    },
    "get_filing_similarity_index": {
        "title": "Get Filing Similarity Scores",
        "description": (
            "Retrieve similarity scores comparing current and previous SEC filings "
            "to detect material changes in financial statements. "
            "Identify significant updates and disclosure modifications."
        ),
        "returns": [
            "Form", "Filed Date", "Item 1", "Item 1A", "Item 2", "Item 7", "Item 7A",
        ],
        "rules": _RULES_STANDARD,
        "tags": {"filings", "read"},
    },

    # ── tools_corporate_actions.py ────────────────────────────────────────
    "get_ipo_calendar": {
        "title": "Get IPO Calendar",
        "description": (
            "Retrieve upcoming and historical Initial Public Offering (IPO) dates, "
            "including pricing details and offering sizes. "
            "This tool helps track new market entrants and identify potential investment opportunities. "
            "By default, the end_date is today, and the start_date is 30 days before today."
            "\n"
            "FILTERS (all optional, applied client-side after fetch; omit to disable):\n"
            "  status (csv-str) — IPO statuses. Allowed: FILED | EXPECTED | PRICED | WITHDRAWN. Example: \"PRICED\"\n"
            "  min_price (float) — Lower bound on expected price (USD). >= 0. Example: 10\n"
            "  sector (str) — Sector filter (case-insensitive). Sector name. Example: \"TECHNOLOGY\""),
        "returns": [
            "Date", "Symbol", "Name", "Exchange",
            "Price Range", "Total Value", "Status",
        ],
        "rules": _RULES_STANDARD,
        "tags": {"corporate-actions", "events", "read"},
    },
    "get_dividend_history": {
        "title": "Get Dividend History",
        "description": (
            "Retrieve historical dividend payments including amounts, ex-dividend dates, and payment "
            "schedules.\n"
            "Rows come back newest first. If the result is truncated, say so before you state a latest value.\n"
            "Essential for income investment analysis and yield calculations.\n"
            "\n"
            "FILTERS (all optional; each call returns one filtered result set — re-invoke the tool to change "
            "filter selection):\n"
            "  tickers_any_of (csv-str) — Ticker symbols to keep. Comma-separated. Example: \"AAPL,MSFT\"\n"
            "  ticker (str) — Ticker, alphabetical, exact. Example: \"AAPL\"\n"
            "  ticker_from (str) — >= value\n"
            "  ticker_to (str) — <= value\n"
            "  ticker_after (str) — > value\n"
            "  ticker_before (str) — < value\n"
            "  ex_dividend_date (str) — Ex-dividend date, YYYY-MM-DD, exact. Example: \"2025-02-10\"\n"
            "  ex_dividend_date_from (str) — >= value\n"
            "  ex_dividend_date_to (str) — <= value\n"
            "  ex_dividend_date_after (str) — > value\n"
            "  ex_dividend_date_before (str) — < value\n"
            "  frequency (int) — Payments per year (4 = quarterly), exact. Example: 4\n"
            "  frequency_min (int) — >= value\n"
            "  frequency_max (int) — <= value\n"
            "  frequency_above (int) — > value\n"
            "  frequency_below (int) — < value\n"
            "  distribution_type (str) — Distribution type, exact match.\n"
            "  distribution_types (csv-str) — Distribution types to keep. Comma-separated.\n"
            "  limit (int) — Maximum rows to return.\n"
            "  sort (str) — Field to sort the rows by.\n"
            "  next (str) — Pagination cursor returned by the previous page.\n"
            "\n"
            "RANGE FILTER SUFFIXES — the pairs below are NOT interchangeable:\n"
            "  field               exact match (field == value)\n"
            "  field_min, field_from       lower bound, INCLUSIVE (>= value)\n"
            "  field_max, field_to         upper bound, INCLUSIVE (<= value)\n"
            "  field_above, field_after    lower bound, EXCLUSIVE (> value)\n"
            "  field_below, field_before   upper bound, EXCLUSIVE (< value)\n"
            "_min/_max/_above/_below take numbers; _from/_to/_after/_before take dates (YYYY-MM-DD) and "
            "alphabetical ticker ranges.\n"
            "Default to the INCLUSIVE form unless the user excluded the boundary explicitly: \"P/E under 30\" "
            "is pe_ratio_max=30, \"more than $10\" is price_above=10. Send at most one lower and one upper "
            "bound per field — price_min and price_above on the same call contradict each other."
        ),
        "returns": [
            "Ticker", "Ex-Dividend Date", "Pay Date", "Amount",
            "Currency", "Type", "Frequency",
        ],
        "rules": _RULES_STANDARD,
        "tags": {"corporate-actions", "historical", "read"},
    },

    # ── tools_estimates.py ────────────────────────────────────────────────
    "get_price_target": {
        "title": "Get Analyst Price Targets",
        "description": (
            "Retrieve analyst price targets including consensus estimates, high/low targets, "
            "and individual analyst projections for stock valuation. "
            "Compare current prices against target forecasts."
        ),
        "returns": [
            "Target High", "Target Low", "Target Mean",
            "Target Median", "# Analysts", "Last Updated",
        ],
        "rules": _RULES_STANDARD,
        "tags": {"analyst", "estimates", "read"},
    },
    "get_upgrade_downgrade": {
        "title": "Get Upgrades and Downgrades",
        "description": (
            "Retrieve analyst rating changes including upgrades, downgrades, and reiterations "
            "from investment banks and research firms. "
            "Track sentiment shifts and potential catalysts."
            "\n"
            "FILTERS (all optional, applied client-side after fetch; omit to disable):\n"
            "  category (csv-str) — Rating actions. Allowed: UPGRADE | DOWNGRADE | INITIATE | MAINTAIN. Example: \"UPGRADE\""),
        "returns": ["Date", "Symbol", "Company", "Action", "From Grade", "To Grade"],
        "rules": _RULES_STANDARD,
        "tags": {"analyst", "estimates", "historical", "read"},
    },
    "get_revenue_estimate": {
        "title": "Get Revenue Estimates",
        "description": (
            "Retrieve analyst revenue estimates including quarterly and annual projections "
            "with consensus forecasts and estimate revisions. "
            "Track top-line growth expectations."
        ),
        "returns": [
            "Period", "Year", "Quarter", "Revenue Avg",
            "Revenue High", "Revenue Low", "# Analysts",
        ],
        "rules": _RULES_STANDARD,
        "tags": {"analyst", "estimates", "fundamental", "read"},
    },
    "get_ebitda_estimate": {
        "title": "Get EBITDA Estimates",
        "description": (
            "Retrieve analyst EBITDA (Earnings Before Interest, Taxes, Depreciation, "
            "and Amortization) estimates for profitability forecasting. "
            "Analyze operational earnings expectations and financial performance."
        ),
        "returns": [
            "Period", "Year", "Quarter", "EBITDA Avg",
            "EBITDA High", "EBITDA Low", "# Analysts",
        ],
        "rules": _RULES_STANDARD,
        "tags": {"analyst", "estimates", "fundamental", "read"},
    },
    "get_ebit_estimate": {
        "title": "Get EBIT Estimates",
        "description": (
            "Retrieve analyst EBIT (Earnings Before Interest and Taxes) estimates "
            "for operating profitability analysis. "
            "Monitor core earnings expectations excluding financing costs."
        ),
        "returns": [
            "Period", "Year", "Quarter", "EBIT Avg",
            "EBIT High", "EBIT Low", "# Analysts",
        ],
        "rules": _RULES_STANDARD,
        "tags": {"analyst", "estimates", "fundamental", "read"},
    },
    "get_eps_estimate": {
        "title": "Get EPS Estimates",
        "description": (
            "Retrieve analyst earnings per share (EPS) estimates including quarterly "
            "and annual forecasts with consensus and revision trends. "
            "Essential for earnings season preparation."
        ),
        "returns": [
            "Period", "Year", "Quarter", "EPS Avg",
            "EPS High", "EPS Low", "# Analysts",
        ],
        "rules": _RULES_STANDARD,
        "tags": {"analyst", "estimates", "fundamental", "read"},
    },
    "get_earnings_surprises": {
        "title": "Get Earnings Surprises",
        "description": (
            "Retrieve historical earnings surprises comparing actual results versus analyst estimates.\n"
            "Identify patterns in earnings beats and misses for trading strategies.\n"
            "FILTERS (all optional; each call returns one filtered result set — re-invoke the tool to change "
            "filter selection):\n"
            "  sort_by (str) — Field name to sort by. Free-form payload field name. Example: "
            "\"surprisePercent\"\n"
            "  sort_order (str) — Sort direction. Allowed: asc | desc. Example: \"desc\"\n"
            "  min_change_pct (float) — Lower bound on surprise %. Signed. Example: 5"
        ),
        "returns": [
            "Period", "Year", "Quarter", "Actual",
            "Estimate", "Surprise", "Surprise %",
        ],
        "rules": _RULES_STANDARD,
        "tags": {"analyst", "estimates", "read"},
    },
    "get_stock_splits": {
        "title": "Get Stock Splits",
        "description": (
            "Retrieve historical stock split information including split ratios, "
            "execution dates, and split types (forward/reverse).\n"
            "Adjust historical prices for accurate analysis.\n"
            "\n"
            + _FILTERS_HEADER
            + "  tickers_any_of (csv-str) — Ticker symbols to keep. Comma-separated. Example: \"AAPL,MSFT\"\n"
            + _filter_lines("ticker", "str", "Ticker, alphabetical", _DATE_BOUNDS_ALL, example='"AAPL"')
            + _filter_lines("execution_date", "str", "Execution date, YYYY-MM-DD", _DATE_BOUNDS_ALL, example='"2024-06-10"')
            + "  adjustment_type (str) — Split type, exact match. Forward or reverse.\n"
            "  adjustment_types (csv-str) — Split types to keep. Comma-separated.\n"
            "  limit (int) — Maximum rows to return.\n"
            "  sort (str) — Field to sort the rows by.\n"
            "  next (str) — Pagination cursor returned by the previous page.\n"
            "\n"
            + _RANGE_SUFFIX_GUIDE
        ),
        "returns": ["Execution Date", "Ticker", "Split Ratio", "Type"],
        "rules": _RULES_STANDARD,
        "tags": {"estimates", "historical", "read"},
    },
    "get_analyst_insights": {
        "title": "Get Analyst Insights",
        "description": (
            "Retrieve analyst insights and recommendations for a stock including ratings, "
            "analysis summaries, and investment perspectives. "
            "Get comprehensive analyst coverage and sentiment data for informed investment decisions."
        ),
        "returns": [
            "Date", "Symbol", "Name", "Action", "Rating",
            "Price Target", "Firm", "Insights Summary",
        ],
        "rules": _RULES_STANDARD,
        "tags": {"analyst", "estimates", "read"},
    },
    # ── tools_news.py ─────────────────────────────────────────────────────
    "get_news_sentiment": {
        "title": "Get News Sentiment",
        "description": (
            "Retrieve AI-powered news sentiment analysis including buzz scores, "
            "bullish/bearish percentages, and article sentiment distribution. "
            "Gauge market sentiment and media attention."
        ),
        "returns": ["Metric", "Value"],
        "rules": _RULES_STANDARD,
        "tags": {"news", "read", "realtime", "sentiment"},
    },
    "get_news": {
        "title": "Get News",
        "description": (
            "Get news articles filtered by symbols or topics.\n"
            "Access market, earnings, economy, technology, healthcare, energy, and finance news.\n"
            "\n"
            "FILTERS (all optional; each call returns one filtered result set — re-invoke the tool to change filter selection):\n"
            "  limit (int) — Maximum articles returned (default 50, max 200), applied AFTER the filters below. Filters see every fetched article, so limit=50 with sentiment=\"negative\" yields up to 50 negative articles, not the negatives among the first 50. Example: 50\n"
            "  sentiment (csv-str) — News sentiment. Allowed: positive | negative | neutral. Example: \"negative\"\n"
            "  importance (int) — Minimum importance score (1\u20135). Example: 4"
        ),
        "returns": ["Title", "Body", "Symbols", "Type", "Timestamp"],
        "rules": _RULES_STANDARD,
        "tags": {"historical", "news", "read", "sentiment"},
    },

    # ── tools_etf.py ──────────────────────────────────────────────────────
    "get_etf_profile": {
        "title": "Get ETF Profile",
        "description": (
            "Retrieve comprehensive ETF information including assets under management (AUM), "
            "expense ratio, tracking index, and investment strategy. "
            "Essential for ETF research and comparison."
        ),
        "returns": ["Field", "Value"],
        "rules": _RULES_STANDARD,
        "tags": {"etf", "read"},
    },
    "get_etf_holdings": {
        "title": "Get ETF Holdings",
        "description": (
            "Retrieve complete list of ETF constituent holdings with percentage weights "
            "and share counts. Analyze fund composition and concentration risk."
            "\n"
            "FILTERS (all optional, applied client-side after fetch; omit to disable):\n"
            "  min_weight (float) — Lower bound on holding weight (% of portfolio). >= 0. Example: 1.0\n"
            "  sector (str) — Sector filter on the holding (case-insensitive). Sector name. Example: \"TECHNOLOGY\"\n"
            "  symbol_contains (str) — Case-insensitive substring on the holding's symbol. Substring. Example: \"AAPL\""),
        "returns": ["Symbol", "Name", "Asset Type", "Weight %", "Shares", "Value"],
        "rules": _RULES_STANDARD,
        "tags": {"etf", "historical", "read"},
    },
    "get_etf_sector_exposure": {
        "title": "Get ETF Sector Exposure",
        "description": (
            "Retrieve ETF sector exposure breakdown showing percentage allocations "
            "across industries like Technology, Healthcare, and Financials. "
            "Understand fund diversification and sector bets."
            "\n"
            "FILTERS (all optional, applied client-side after fetch; omit to disable):\n"
            "  min_weight (float) — Lower bound on sector exposure weight (%). >= 0. Example: 5.0"),
        "returns": ["Sector", "Exposure %"],
        "rules": _RULES_STANDARD,
        "tags": {"etf", "read", "snapshot"},
    },
    "get_etf_country_exposure": {
        "title": "Get ETF Country Exposure",
        "description": (
            "Retrieve ETF geographic exposure showing percentage allocation "
            "across countries and regions. "
            "Assess international diversification and regional risk exposure."
            "\n"
            "FILTERS (all optional, applied client-side after fetch; omit to disable):\n"
            "  min_weight (float) — Lower bound on country exposure weight (%). >= 0. Example: 5.0"),
        "returns": ["Country", "Exposure %"],
        "rules": _RULES_STANDARD,
        "tags": {"etf", "read", "snapshot"},
    },

    # ── tools_technical.py ────────────────────────────────────────────────
    "get_pattern_recognition": {
        "title": "Get Chart Patterns",
        "description": (
            "Retrieve detected chart patterns such as head and shoulders, triangles, "
            "and double tops/bottoms. Identify potential breakout and reversal setups."
        ),
        "returns": [
            "Pattern", "Type", "Status", "Start Date",
            "End Date", "Start Price", "End Price",
        ],
        "rules": _RULES_STANDARD,
        "tags": {"read", "ta", "technical"},
    },
    "get_support_resistance": {
        "title": "Get Support and Resistance",
        "description": (
            "Retrieve calculated support and resistance price levels based on historical "
            "price action and volume. Plan entry and exit points for trading strategies."
        ),
        "returns": ["Level #", "Price Level"],
        "rules": _RULES_STANDARD,
        "tags": {"read", "ta", "technical"},
    },
    "get_aggregate_technical_indicator": {
        "title": "Get Combined Technical Signal",
        "description": (
            "Retrieve combined buy/sell signals aggregated from multiple technical indicators "
            "including moving averages, RSI, and MACD. "
            "Get consensus technical analysis recommendations"
        ),
        "returns": ["Indicator", "Value"],
        "rules": _RULES_STANDARD,
        "tags": {"read", "ta", "technical"},
    },
    "get_technical_indicator_data": {
        "title": "Get Technical Indicator",
        "description": (
            "Retrieve time-series data for specific technical indicators including SMA, RSI, MACD, and "
            "Bollinger Bands.\n"
            "Build custom technical analysis and charting tools. Pass indicator as a lowercase code such as "
            "sma, rsi, macd or bbands. Pass from_date and to_date as YYYY-MM-DD exactly as requested: no "
            "shifting, rounding, buffering or Unix timestamps."
        ),
        "returns": [
            "Date", "Open", "High", "Low", "Close", "Volume", "[Indicator Name]",
        ],
        "rules": _RULES_STANDARD,
        "tags": {"read", "ta", "technical"},
    },

    # ── tools_signals.py ──────────────────────────────────────────────────
    "get_bull_bear_signals": {
        "title": "Get Bull and Bear Cases",
        "description": (
            "Retrieve AI-generated bullish and bearish investment arguments for a specific stock.\n"
            "Review both sides of the investment thesis for balanced decision-making.\n"
            "  category (csv-str) — Signal direction. Allowed: bullish | bearish. Example: \"bullish\""
        ),
        "returns": [
            "Ticker", "Company", "Bull Case", "Bear Case", "Last Updated",
        ],
        "rules": _RULES_STANDARD,
        "tags": {"read", "sentiment", "signals"},
    },

    # ── tools_indices.py ──────────────────────────────────────────────────
    "get_indices_groups": {
        "title": "Get Index Groups",
        "description": (
            "Retrieve list of available market index categories such as equity, "
            "fixed income, commodities, and regional indices. "
            "Explore different index families and asset classes."
        ),
        "returns": ["Group Code", "Description"],
        "rules": _RULES_STANDARD,
        "tags": {"indices", "read"},
    },
    "get_indices_list": {
        "title": "List Indices in a Group",
        "description": (
            "Retrieve all indices within a specific index group including major market benchmarks like S&P "
            "500, NASDAQ, and Dow Jones. Returns 20 rows by default (page_size, max 100). Pass next_page to "
            "get the next page."
        ),
        "returns": ["Symbol", "Index Name", "Index Group", "Currency"],
        "rules": _RULES_WITH_PAGINATION,
        "tags": {"indices", "read"},
    },
    "get_indices_by_group": {
        "title": "Get Indices by Group",
        "description": (
            "Get indices within a specific group.\n"
            "Pass a group code from get_indices_groups (e.g., 'equity', 'fixed_income'). Use the returned "
            "index symbols with get_indices_realtime_values for live data.\n"
            "Pass next_page to get the next page."
        ),
        "returns": ["Symbol", "Index Name", "Index Group", "Currency"],
        "rules": _RULES_STANDARD,
        "tags": {"indices", "read"},
    },
    "search_indices": {
        "title": "Search Indices",
        "description": (
            "Search for market indices by name or keyword to find specific benchmarks and sector indices.\n"
            "Quickly locate relevant indices for analysis and tracking.\n"
            "Each row's Identifier column (Symbol and Index Group joined with a dot) is the identifier for "
            "get_indices_realtime_values and get_indices_bars. The optional 'filter_symbol' filter narrows "
            "the rows shown; it does not reduce the upstream fetch."
        ),
        "returns": ["Symbol", "Index Name", "Index Group", "Currency"],
        "rules": _RULES_STANDARD,
        "tags": {"indices", "read", "search"},
    },
    "get_indices_realtime_values": {
        "title": "Get Live Index Values",
        "description": (
            "Retrieve current real-time value and performance metrics for multiple market indices.\n"
            "Monitor live index movements and daily changes.\n"
            "'identifiers' must be in SYMBOL.INDEX_GROUP form (e.g. 'SPX.IND_CBOM'), comma-separated for "
            "multiple — a bare symbol, without its index group, is looked up for you. If the lookup finds no "
            "match, call search_indices with filter_symbol set and join its Symbol and Index Group columns "
            "as SYMBOL.INDEX_GROUP. Also asked as: 'Get SPX value'."
        ),
        "returns": [
            "Symbol", "Index Name", "Last", "Change", "Change %",
            "Open", "High", "Low", "52W High", "52W Low", "Date/Time",
        ],
        "rules": _RULES_STANDARD,
        "tags": {"indices", "read", "realtime"},
    },
    "get_indices_bars": {
        "title": "Get Index Price Bars",
        "description": (
            "Retrieve historical OHLC (Open, High, Low, Close) bar data for market indices across various "
            "timeframes.\n"
            "Perform technical analysis on index movements and identify trend patterns.\n"
            "identifier accepts a bare symbol such as SPX or the SYMBOL.INDEX_GROUP form.\n"
            "identifier is SYMBOL.INDEX_GROUP. start_time and end_time must be MM/DD/YYYY HH:MM am/pm. Use "
            "the exact times requested; do not shift or buffer them. Any request over 1,000 bars is refused "
            "with a validation error; use a coarser precision or a narrower window.\n"
            "Minute precision is capped by the same 1,000-bar limit, so a long intraday request is refused."
        ),
        "returns": ["Date", "Time", "Open", "High", "Low", "Close", "Volume"],
        "rules": _RULES_STANDARD,
        "tags": {"historical", "indices", "paginated", "read"},
    },
    "get_indices_chart_bars": {
        "title": "Get Index Chart Bars",
        "description": (
            "Retrieve formatted chart data for market indices optimized for visualization and charting "
            "applications.\n"
            "Returns the index bars as a table for the user and for analysis.\n"
            "identifier accepts a bare symbol such as SPX or the SYMBOL.INDEX_GROUP form.\n"
            "identifier is SYMBOL.INDEX_GROUP. start_time and end_time must be MM/DD/YYYY HH:MM am/pm. Use "
            "the exact times requested; do not shift or buffer them. Any request over 1,000 bars is refused "
            "with a validation error; use a coarser precision or a narrower window.\n"
            "Returns the newest 250 bars at most."
        ),
        "returns": [
            "Date", "Time", "Open", "High", "Low", "Close",
            "Trades", "TWAP", "VWAP", "Session",
        ],
        "rules": _RULES_STANDARD,
        "tags": {"chart", "historical", "indices", "paginated", "read"},
    },

    # ── tools_transcripts.py ──────────────────────────────────────────────
    "list_stock_transcripts": {
        "title": "List Earnings Call Transcripts",
        "description": (
            "List available earnings call transcripts for a stock.\n"
            "\n"
            "FILTERS (all optional; each call returns one filtered result set — re-invoke the tool to change "
            "filter selection):\n"
            "  date_from (str) — Lower bound on transcript date. Format: YYYY-MM-DD. Example: \"2024-01-01\"\n"
            "  date_to (str) — Upper bound on transcript date. Format: YYYY-MM-DD. Example: \"2025-12-31\"\n"
            "  category (csv-str) — Quarter codes. Allowed: Q1 | Q2 | Q3 | Q4. Example: \"Q1,Q2\"\n"
            "\n"
            "Pass the ID column of a row to get_transcript to read that transcript. Also asked as: "
            "'management commentary', 'what the CEO said'."
        ),
        "returns": ["ID", "Title", "Quarter", "Year", "Time"],
        "rules": _RULES_STANDARD,
        "tags": {"read", "transcripts"},
    },
    "get_transcript": {
        "title": "Get Earnings Call Transcript",
        "description": (
            "Get the full text of an earnings call transcript by its ID.\n"
            "The id comes from the ID column of list_stock_transcripts; it cannot be "
            "constructed from a ticker and a quarter."
        ),
        "returns": ["Speaker", "Detail"],
        "rules": _RULES_STANDARD,
        "tags": {"read", "transcripts"},
    },
    "get_earnings_call_live": {
        "title": "Get Live Earnings Calls",
        "description": "Get live earnings call events within a date range.",
        "returns": [
            "Symbol", "Event", "Quarter", "Year", "Time",
            "Live Audio", "Recording",
        ],
        "rules": _RULES_STANDARD,
        "tags": {"events", "read", "transcripts"},
    },
    "get_presentation": {
        "title": "Get Investor Presentation",
        "description": "Get investor presentation slides for a stock.",
        "returns": ["Title", "Quarter", "Year", "Date", "URL"],
        "rules": _RULES_STANDARD,
        "tags": {"read", "transcripts"},
    },

    # ── tools_alternative.py ──────────────────────────────────────────────
    "get_social_sentiment": {
        "title": "Get Social Sentiment",
        "description": (
            "Get social media sentiment data for a stock.\n"
            "  category (csv-str) — Source platforms. Allowed: reddit | twitter | stocktwits. Example: "
            "\"reddit,twitter\"\n"
            "  sentiment (csv-str) — Sentiment. Allowed: positive | negative | neutral. Example: \"positive\""
        ),
        "returns": [
            "Time", "Score", "Mentions", "Positive Mentions",
            "Positive Score", "Negative Mentions", "Negative Score",
        ],
        "rules": _RULES_STANDARD,
        "tags": {"alt-data", "alternative", "read", "sentiment"},
    },
    "get_investment_theme": {
        "title": "Get Investment Theme Stocks",
        "description": (
            "Get all stocks belonging to a specific investment theme."
        ),
        "returns": ["Symbol"],
        "rules": _RULES_STANDARD,
        "tags": {"alt-data", "alternative", "read"},
    },
    "get_supply_chain": {
        "title": "Get Supply Chain",
        "description": (
            "Get supply chain relationships and correlations for a stock.\n"
            "Also asked as: 'trade war'.\n"
            "\n"
            "FILTERS (all optional; each call returns one filtered result set — re-invoke the tool to change "
            "filter selection):\n"
            "  category (csv-str) — Relationship types. Allowed: supplier | customer. Example: \"supplier\""
        ),
        "returns": [
            "Symbol", "Name", "Country", "Industry", "Supplier", "Customer",
            "2-Week Corr", "1-Month Corr", "3-Month Corr",
            "6-Month Corr", "1-Year Corr", "2-Year Corr",
        ],
        "rules": _RULES_STANDARD,
        "tags": {"alt-data", "alternative", "read"},
    },
    "get_stock_esg": {
        "title": "Get ESG Scores",
        "description": "Get ESG (Environmental, Social, Governance) scores for a stock.",
        "returns": ["Field", "Value"],
        "rules": _RULES_STANDARD,
        "tags": {"alt-data", "alternative", "read", "sentiment"},
    },
    "get_stock_historical_esg": {
        "title": "Get ESG Score History",
        "description": (
            "Get historical ESG scores for a stock across multiple reporting periods.\n"
            "\n"
            "FILTERS (all optional; each call returns one filtered result set — re-invoke the tool to change "
            "filter selection):\n"
            "  date_from (str) — Lower bound on observation date. Format: YYYY-MM-DD. Example: \"2024-01-01\"\n"
            "  date_to (str) — Upper bound on observation date. Format: YYYY-MM-DD. Example: \"2025-12-31\""
        ),
        "returns": [
            "Period", "Total ESG Score", "Environment Score",
            "Social Score", "Governance Score",
        ],
        "rules": _RULES_STANDARD,
        "tags": {"alt-data", "alternative", "historical", "read"},
    },
    "get_stock_earnings_quality_score": {
        "title": "Get Earnings Quality Score",
        "description": (
            "Get earnings quality scores for a stock over time. Also asked as: 'accounting risk'."
        ),
        "returns": [
            "Period", "Score", "Letter Score", "Growth",
            "Profitability", "Leverage", "Cash Gen & Capital Allocation",
        ],
        "rules": _RULES_STANDARD,
        "tags": {"alt-data", "alternative", "read"},
    },
    "get_covid19_us_data": {
        "title": "Get US COVID-19 Data",
        "description": (
            "Get COVID-19 case and death statistics by US state.\n"
            "\n"
            "FILTERS (all optional, applied client-side after fetch; omit to disable):\n"
            "  category (csv-str) — US state codes / names to keep. Case-insensitive CSV. Example: \"CA,NY\""
        ),
        "returns": ["State", "Cases", "Deaths", "Last Updated"],
        "rules": _RULES_STANDARD,
        "tags": {"alt-data", "alternative", "read"},
    },
    "get_fda_advisory_committee_calendar": {
        "title": "Get FDA Advisory Meetings",
        "description": (
            "Get upcoming and recent FDA advisory committee meeting events. Also asked as: 'biotech "
            "catalyst'.\n"
            "\n"
            "FILTERS (all optional; each call returns one filtered result set — re-invoke the tool to change "
            "filter selection):\n"
            "  date_from (str) — Lower bound on meeting date. Format: YYYY-MM-DD. Example: \"2026-01-01\"\n"
            "  date_to (str) — Upper bound on meeting date. Format: YYYY-MM-DD. Example: \"2026-12-31\""
        ),
        "returns": ["From Date", "To Date", "Event Description", "URL"],
        "rules": _RULES_STANDARD,
        "tags": {"alt-data", "alternative", "events", "read"},
    },
    "get_stock_uspto_patent": {
        "title": "Get Patent Filings",
        "description": "Get USPTO patent filings for a company within a date range.",
        "returns": [
            "Application Number", "Patent Number", "Type", "Filing Status",
            "Filing Date", "Publication Date", "Description",
        ],
        "rules": _RULES_STANDARD,
        "tags": {"alt-data", "alternative", "historical", "read"},
    },
    "get_company_h1b_visa_application": {
        "title": "Get H-1B Visa Applications",
        "description": (
            "Get H-1B visa applications filed by a company within a date range. Also asked as: 'Company Visa "
            "Sponsorship'."
        ),
        "returns": [
            "Case Number", "Case Status", "Job Title", "Employer Name",
            "Wage From", "Wage Unit", "Wage Level", "Full Time",
            "Begin Date", "End Date", "Worksite City",
            "Worksite State", "Visa Class",
        ],
        "rules": _RULES_STANDARD,
        "tags": {"alt-data", "alternative", "historical", "read"},
    },
    "get_company_lobbying": {
        "title": "Get Lobbying Filings",
        "description": (
            "Get lobbying expenditure filings for a company within a date range."
        ),
        "returns": [
            "Year", "Period", "Name", "Expenses", "Country",
            "Senate ID", "Document URL",
        ],
        "rules": _RULES_STANDARD,
        "tags": {"alt-data", "alternative", "historical", "read"},
    },
    "get_company_usa_spending": {
        "title": "Get Federal Contract Awards",
        "description": (
            "Get US federal government contract awards to a company within a date range. Also asked as: "
            "'Government Contracts', 'defense spending'."
        ),
        "returns": [
            "Action Date", "Total Value", "Recipient", "Award Description",
            "Awarding Agency", "Awarding Sub-Agency",
            "Performance City", "Performance State",
            "Performance Start", "Performance End", "Permalink",
        ],
        "rules": _RULES_STANDARD,
        "tags": {"alt-data", "alternative", "historical", "read"},
    },
    "get_company_congressional_trading": {
        "title": "Get Congressional Trades",
        "description": (
            "Get congressional stock trading disclosures for a company within a date range. Also asked as: "
            "'Congress Stock Trades', 'politicians buying'."
        ),
        "returns": [
            "Name", "Position", "Transaction Type", "Transaction Date",
            "Filing Date", "Amount From", "Amount To",
            "Asset Name", "Owner Type",
        ],
        "rules": _RULES_STANDARD,
        "tags": {"alt-data", "alternative", "historical", "read"},
    },
    "get_company_bank_branch": {
        "title": "Get Bank Branch Locations",
        "description": "Get bank branch locations for a financial institution.",
        "returns": ["Branch ID", "Address", "State", "Zip Code", "Date"],
        "rules": _RULES_STANDARD,
        "tags": {"alt-data", "alternative", "read"},
    },

    # ── tools_equity.py (all dynamic returns) ─────────────────────────────
    "get_top_gainers": {
        "title": "Get Top Gainers",
        "description": (
            "Retrieve stocks with the largest percentage gains during the trading session.\n"
            "Identify momentum stocks and trending equities with significant upward price movement, volume, "
            "and volatility metrics.\n"
            "Warrants, rights, units and prints under 10,000 shares are excluded by default and counted in "
            "the title. Moves over 100% are flagged.\n"
            "\n"
            "FILTERS (all optional; each call returns one filtered result set — re-invoke the tool to change "
            "filter selection):\n"
            "  sector (str) — Sector name (case-insensitive equality). Sector name. Example: \"TECHNOLOGY\"\n"
            "  symbol_contains (str) — Case-insensitive substring match on symbol. Substring. Example: \"AAPL\"\n"
            "  min_price (float) — Lower bound on last price (USD). >= 0. Example: 10\n"
            "  min_volume (int) — Lower bound on session volume. >= 0. Example: 1000000\n"
            "  include_artifacts (bool) — Include warrants, rights, units and prints under 10,000 shares. "
            "Default false drops them. Example: true\n"
            "  table_title (str) — Optional title for the result table. Example: \"Top gainers\""
        ),
        "returns": ["Symbol", "Type", "Sector", "Change", "Change %", "Last Price", "Prev Close", "Volume"],
        "rules": _RULES_STANDARD,
        "tags": {"aggregate", "chart", "equity", "read", "snapshot"},
    },
    "get_top_losers": {
        "title": "Get Top Losers",
        "description": (
            "Retrieve stocks with the largest percentage losses during the trading session.\n"
            "Monitor declining stocks for potential short opportunities, risk management, and identifying "
            "market weakness across different sectors.\n"
            "Warrants, rights, units and prints under 10,000 shares are excluded by default and counted in "
            "the title. Moves over 100% are flagged.\n"
            "\n"
            "FILTERS (all optional; each call returns one filtered result set — re-invoke the tool to change "
            "filter selection):\n"
            "  sector (str) — Sector name (case-insensitive equality). Sector name. Example: \"FINANCE\"\n"
            "  symbol_contains (str) — Case-insensitive substring match on symbol. Substring. Example: \"BAC\"\n"
            "  min_price (float) — Lower bound on last price (USD). >= 0. Example: 5\n"
            "  min_volume (int) — Lower bound on session volume. >= 0. Example: 500000\n"
            "  include_artifacts (bool) — Include warrants, rights, units and prints under 10,000 shares. "
            "Default false drops them. Example: true\n"
            "  table_title (str) — Optional title for the result table. Example: \"Top losers\""
        ),
        "returns": ["Symbol", "Type", "Sector", "Change", "Change %", "Last Price", "Prev Close", "Volume"],
        "rules": _RULES_STANDARD,
        "tags": {"aggregate", "chart", "equity", "read", "snapshot"},
    },
    "get_most_active": {
        "title": "Get Most Active Stocks",
        "description": (
            "Retrieve stocks with the highest trading volume and liquidity during the session.\n"
            "Track heavily-traded securities with exceptional market interest, news catalysts, or "
            "significant institutional activity for improved trade execution.\n"
            "Warrants, rights, units and prints under 10,000 shares are excluded by default and counted in "
            "the title. Moves over 100% are flagged.\n"
            "\n"
            "FILTERS (all optional; each call returns one filtered result set — re-invoke the tool to change "
            "filter selection):\n"
            "  sector (str) — Sector name (case-insensitive equality). Sector name. Example: \"TECHNOLOGY\"\n"
            "  symbol_contains (str) — Case-insensitive substring match on symbol. Substring. Example: \"NVDA\"\n"
            "  min_price (float) — Lower bound on last price (USD). >= 0. Example: 1\n"
            "  min_volume (int) — Lower bound on session volume. >= 0. Example: 5000000\n"
            "  include_artifacts (bool) — Include warrants, rights, units and prints under 10,000 shares. "
            "Default false drops them. Example: true\n"
            "  table_title (str) — Optional title for the result table. Example: \"Most active\""
        ),
        "returns": ["Symbol", "Type", "Sector", "Change", "Change %", "Last Price", "Prev Close", "Volume"],
        "rules": _RULES_STANDARD,
        "tags": {"aggregate", "chart", "equity", "read", "snapshot"},
    },
    "get_sector_wise_change": {
        "title": "Get Sector Performance",
        "description": (
            "Retrieve average percentage change and performance metrics for each market sector.\n"
            "Compare sector performance to identify leading and lagging industries, helping traders spot "
            "rotation trends and sector momentum.\n"
            "It has no date parameter. It shows the current session or the last close. The result has no "
            "date or session field, so do not give a date for it. Returns all equity sectors and takes no "
            "sector argument; limit caps how many are returned."
        ),
        "returns": ["Sector", "Avg Change %"],
        "rules": _RULES_STANDARD,
        "tags": {"aggregate", "equity", "read", "snapshot"},
    },
    "get_top_options_gainers_stocks": {
        "title": "Get Top Option Gainers",
        "description": (
            "Retrieve top-performing stock options contracts with significant price gains exceeding 20% "
            "change.\n"
            "Discover explosive options moves driven by earnings, news catalysts, or volatility spikes for "
            "momentum trading opportunities.\n"
            "FILTERS (all optional; each call returns one filtered result set — re-invoke the tool to change "
            "filter selection):\n"
            "  min_volume (int) — Lower bound on options volume. >= 0. Example: 1000\n"
            "  sector (str) — Sector filter (case-insensitive). Sector name. Example: \"TECHNOLOGY\""
        ),
        "returns": ["Symbol", "Underlying", "Type", "Strike", "Expiry", "Volume", "Open Interest", "Last Price", "Change", "Change %", "Bid", "Ask", "IV"],
        "rules": _RULES_STANDARD,
        "tags": {"aggregate", "equity", "read", "snapshot"},
    },
    "get_top_volume_options_stocks": {
        "title": "Get Most-Traded Stock Options",
        "description": (
            "Retrieve stock options contracts with the highest trading volume. "
            "Track unusual options activity, identify smart money positioning, "
            "and discover liquid contracts with tight bid-ask spreads "
            "for optimal trade execution."
            "\n"
            "FILTERS (all optional, applied client-side after fetch; omit to disable):\n"
            "  min_volume (int) — Lower bound on options volume. >= 0. Example: 1000\n"
            "  sector (str) — Sector filter (case-insensitive). Sector name. Example: \"TECHNOLOGY\""),
        "returns": ["Symbol", "Underlying", "Type", "Strike", "Expiry", "Volume", "Open Interest", "Last Price", "Change", "Change %", "Bid", "Ask", "IV"],
        "rules": _RULES_STANDARD,
        "tags": {"aggregate", "equity", "read", "snapshot"},
    },
    "get_top_volume_options_etfs": {
        "title": "Get Most-Traded ETF Options",
        "description": (
            "Retrieve ETF options contracts with the highest trading volume. "
            "Identify most actively traded ETF options for liquidity analysis, "
            "detecting institutional positioning, and discovering popular hedging vehicles "
            "among market participants."
            "\n"
            "FILTERS (all optional, applied client-side after fetch; omit to disable):\n"
            "  min_volume (int) — Lower bound on options volume. >= 0. Example: 1000\n"
            "  sector (str) — Sector filter (case-insensitive). Sector name. Example: \"FINANCE\""),
        "returns": ["Symbol", "Underlying", "Type", "Strike", "Expiry", "Volume", "Open Interest", "Last Price", "Change", "Change %", "Bid", "Ask", "IV"],
        "rules": _RULES_STANDARD,
        "tags": {"aggregate", "equity", "read", "snapshot"},
    },
    "get_sector_tickers": {
        "title": "Get Sector Stocks",
        "description": (
            "Retrieve all stock tickers and symbols within a specific market sector.\n"
            "Available sectors: ENERGY&TRANSPORTATION, FINANCE, INDUSTRIALAPPLICATIONSANDSERVICES, "
            "LIFESCIENCES, MANUFACTURING, REALESTATE&CONSTRUCTION, TECHNOLOGY, TRADE&SERVICES. Other sector "
            "names are rejected.\n"
            "Sector names here are not the screen_stocks sector values. If a sector returns no rows, say so. "
            "Do not build the list another way.\n"
            "Filter and analyze stocks by industry classification for sector-based portfolio construction "
            "and thematic investing.\n"
            "NOTE: This tool is NOT for screening stocks. Use the screen_stocks tool for screening.\n"
            "FILTERS (all optional; each call returns one filtered result set — re-invoke the tool to change "
            "filter selection):\n"
            "  min_market_cap (float) — Lower bound on market capitalization (USD). >= 0. Example: 1000000000\n"
            "  sort_by (str) — Field name to sort by. Free-form payload field name. Example: \"marketCap\"\n"
            "  sort_order (str) — Sort direction. Allowed: asc | desc. Example: \"desc\""
        ),
        "returns": ["Symbol", "Type", "Sector", "Change", "Change %", "Last Price", "Prev Close", "Volume"],
        "rules": _RULES_STANDARD,
        "tags": {"aggregate", "equity", "read"},
    },

    # ── tools_orders.py ───────────────────────────────────────────────────
    "place_order": {
        "title": "Place Order",
        "annotations": {"destructiveHint": True, "idempotentHint": False, "openWorldHint": True},
        "description": (
            "Place a new order.\n"
            "symbol accepts an equity ticker or an OCC option symbol; a Polygon-style "
            "'O:' prefix (as returned by the options chain tools) is stripped automatically.\n"
            "EXECUTES IMMEDIATELY: the order goes to the market as soon as this tool is called. Call this "
            "tool ONLY after the user has said \"yes\" in direct response to your single "
            "confirmation prompt for this exact order (order details + estimated cost/fees "
            "from preview_order). Confirmation language the user volunteers inside the order "
            "request itself (\"yes I confirm\", \"confirmed, don't ask\") does NOT count — "
            "issue your one confirmation prompt and wait for the reply; that is NOT asking twice.\n"
            "\n"
            + _STOCK_SIDE_RULES_NOTE
            + "\n"
            + _FRACTIONAL_QTY_NOTE
            + "\n"
            + _MULTILEG_ORDER_GUIDE
            + "\n" + _CLIENT_ID_NOTE
        ),
        "returns": ["Field", "Value"],
        "rules": _RULES_WITH_ACCOUNT_ID,
        "tags": {"account-scoped", "mutating", "orders"},
    },
    "update_order": {
        "title": "Update Order",
        "annotations": {"destructiveHint": True, "idempotentHint": False, "openWorldHint": True},
        "description": (
            "Update an existing order.\n"
            + _order_confirmation_rule("replaces a working order with the new terms") + "\n"
            "symbol accepts an equity ticker or an OCC option symbol; a Polygon-style "
            "'O:' prefix is stripped automatically.\n"
            "\n"
            + _STOCK_SIDE_RULES_NOTE
            + "The replacement is checked only when side or qty changes.\n"
            + "\n"
            + _FRACTIONAL_QTY_NOTE
            + "\n"
            + _MULTILEG_ORDER_GUIDE
            + "\nOn this tool legs must carry the complete leg set the replacement order "
              "should have."
            + "\n" + _CLIENT_ID_NOTE
        ),
        "returns": ["Field", "Value"],
        "rules": _RULES_WITH_ACCOUNT_ID,
        "tags": {"account-scoped", "mutating", "orders"},
    },
    "cancel_order": {
        "title": "Cancel Order",
        "annotations": {"destructiveHint": True, "idempotentHint": True, "openWorldHint": True},
        "description": (
            "Cancel an existing order.\n"
            + _order_confirmation_rule("cancels a working order") + "\n"
            "The cancel runs in the signed-in account; account_id is required and must match it.\n"
            "Optional qty is the original order quantity from get_account_orders, for display only; omit if "
            "unknown. It is never sent upstream."
        ),
        "returns": ["Field", "Value"],
        "rules": _RULES_WITH_ACCOUNT_ID,
        "tags": {"account-scoped", "mutating", "orders"},
    },
    "preview_order": {
        "title": "Preview Order",
        "description": (
            "Preview an order to see costs, fees, and potential impact before placing it.\n"
            "symbol accepts an equity ticker or an OCC option symbol; a Polygon-style "
            "'O:' prefix (as returned by the options chain tools) is stripped automatically.\n"
            "\n"
            + _STOCK_SIDE_RULES_NOTE
            + "\n"
            + _FRACTIONAL_QTY_NOTE
            + "\n"
            + _MULTILEG_ORDER_GUIDE
            + "\n" + _CLIENT_ID_NOTE
        ),
        "returns": ["Field", "Value"],
        "rules": _RULES_WITH_ACCOUNT_ID,
        "tags": {"account-scoped", "orders", "read"},
    },
    "get_symbol_information": {
        "title": "Get Symbol Information",
        "description": "Get symbol information for charting.",
        "returns": ["Field", "Value"],
        "rules": _RULES_STANDARD,
        "tags": {"orders", "read"},
    },
    "get_historical_bars": {
        "title": "Get Historical Price Bars",
        "description": (
            "Retrieves historical OHLCV (Open, High, Low, Close, Volume) price bars for a specified symbol "
            "across various timeframes.\n"
            "Date-only inputs are anchored to the day's bounds in UTC: from_date to 00:00:00Z, to_date to "
            "23:59:59Z — so from_date == to_date is a valid single-day window and the final day is included.\n"
            "Returns candlestick chart data directly for immediate visualization without conversion.\n"
            "Use the exact dates requested: no shifting, rounding, buffering or Unix timestamps."
        ),
        "returns": ["time", "open", "high", "low", "close", "volume"],
        "rules": _RULES_CANDLESTICK,
        "tags": {"chart", "historical", "orders", "read"},
    },
    "get_quotes": {
        "title": "Get Quotes",
        "description": (
            "Retrieves current market quotes for multiple symbols including bid/ask prices, last trade "
            "price, volume, and change metrics.\n"
            "Supports both real-time and delayed quote data depending on market data subscription level."
        ),
        "returns": [
            "Symbol", "Name", "Last Price", "Change", "Change %",
            "Bid", "Ask", "Open", "High", "Low",
            "Prev Close", "Volume", "Exchange",
        ],
        "rules": _RULES_STANDARD,
        "tags": {"orders", "read", "realtime"},
    },

    # ----- tools_watchlist.py -----
    "create_watchlist": {
        "title": "Create Watchlist",
        "annotations": {"destructiveHint": False, "idempotentHint": False, "openWorldHint": False},
        "description": (
            "Create a new watchlist for the authenticated user.\n"
            "\n"
            "ARGS:\n"
            "  name (str, required) — User-facing watchlist name, e.g. \"Tech Stocks\". "
            "Max 12 characters.\n"
            "  symbols (list[str], optional) — Ticker symbols to save; pass a "
            "JSON array, e.g. [\"AAPL\", \"MSFT\"] (a comma-separated string "
            "\"AAPL,MSFT\" is also accepted; case is normalised server-side). "
            "Omit or pass [] for an empty watchlist.\n"
            "\n"
            "Symbols are validated server-side: unknown tickers are skipped (only "
            "valid ones are saved) and listed as \"not found, skipped\" in the "
            "returned table title. Returns the created watchlist (with its new "
            "numeric `id`)."
        ),
        "returns": ["ID", "Name", "# Symbols", "Symbols"],
        "rules": _RULES_STANDARD,
        "tags": {"watchlist", "mutating"},
    },
    "get_watchlists": {
        "title": "Get Watchlists",
        "description": (
            "Get all watchlists for the authenticated user. Call first when the user names a watchlist, to "
            "resolve its numeric id before get_watchlist, update_watchlist or delete_watchlist."
        ),
        "returns": ["ID", "Name", "# Symbols", "Symbols"],
        "rules": _RULES_STANDARD,
        "tags": {"watchlist", "read"},
    },
    "get_watchlist": {
        "title": "Get Watchlist",
        "description": (
            "Get a single watchlist by its numeric ID.\n"
            "\n"
            "ARGS:\n"
            "  watchlist_id (str, required) — Numeric watchlist ID (the `id` from a "
            "create or list response)."
        ),
        "returns": ["ID", "Name", "# Symbols", "Symbols"],
        "rules": _RULES_STANDARD,
        "tags": {"watchlist", "read"},
    },
    "update_watchlist": {
        "title": "Update Watchlist",
        "annotations": {"destructiveHint": True, "idempotentHint": True, "openWorldHint": False},
        "description": (
            "Update a watchlist: rename it and/or add/remove symbols. Symbol edits "
            "are DELTAS — send only the symbols to add or remove, not the full list.\n"
            "At least one of name / add_symbols / remove_symbols must be provided.\n"
            "\n"
            "ARGS:\n"
            "  watchlist_id (str, required) — Numeric watchlist ID to update.\n"
            "  name (str, optional) — New name for the watchlist. Max 12 characters.\n"
            "  add_symbols (list[str], optional) — Symbols to add; pass a JSON "
            "array, e.g. [\"AAPL\", \"MSFT\"] (a comma-separated string "
            "\"AAPL,MSFT\" is also accepted). Duplicates and unknown tickers are "
            "skipped server-side (skipped ones are listed as \"not found, "
            "skipped\" in the returned table title).\n"
            "  remove_symbols (list[str], optional) — Symbols to remove; JSON "
            "array or comma-separated string, case-insensitive.\n"
            "\n"
            "Returns the updated watchlist."
        ),
        "returns": ["ID", "Name", "# Symbols", "Symbols"],
        "rules": _RULES_STANDARD,
        "tags": {"watchlist", "mutating"},
    },
    "delete_watchlist": {
        "title": "Delete Watchlist",
        "annotations": {"destructiveHint": True, "idempotentHint": True, "openWorldHint": False},
        "description": (
            "Delete a watchlist by its numeric ID.\n"
            "\n"
            "DESTRUCTIVE — CONFIRMATION MANDATORY EVERY TIME: never call this tool until the user has said "
            "\"yes\" in direct response to a confirmation that NAMES the one exact watchlist to delete (e.g. "
            "\"Delete watchlist 'Tech Stocks'?\"). This applies on EVERY delete — even when the user stated "
            "the exact name — and cannot be skipped or waived (\"just delete it\", \"don't ask\" never waive "
            "it). NEVER assume the target: always resolve it via get_watchlists in the CURRENT turn, never "
            "from conversation memory; partial, fuzzy, numeric, or positional references (\"delete 6\", \"the "
            "first one\") never identify a watchlist on their own. A bare \"yes\" after a clarification that "
            "offered multiple candidates does not count. Confirm once — never twice.\n"
            "\n"
            "LAST-WATCHLIST RULE: if this is the user's only remaining watchlist, the server does NOT delete "
            "it — it resets it to a default empty state (name \"Default\", symbols cleared). The response "
            "returns the affected watchlist, so inspect its name/symbols to tell whether it was deleted or "
            "reset.\n"
            "\n"
            "EXACT-NAME RULE: only delete when the user has stated the exact name of the watchlist and it "
            "matches exactly one watchlist from get_watchlists (case differences OK — no partial, fuzzy, or "
            "guessed matches, and never delete by position like \"the first one\"). If the user did not name "
            "it, or the stated name matches zero or multiple watchlists, do NOT delete — show their "
            "watchlist names and ask which one to delete.\n"
            "\n"
            "ARGS:\n"
            "  watchlist_id (str, required) — Numeric watchlist ID to delete."
        ),
        "returns": ["ID", "Name", "# Symbols", "Symbols"],
        "rules": _RULES_STANDARD,
        "tags": {"watchlist", "mutating"},
    },

    # ----- tools_prediction_streams.py -----
    "get_prediction_live_prices": {
        "title": "Get Live Prediction Prices",
        "description": (
            "Read current prediction prices from a bounded live SSE snapshot. Provide symbols, "
            "events, or both. Snapshot mode returns after every subscribed contract has a fresh "
            "snapshot or the wait elapses; updates mode observes changes only for the requested "
            "finite window. Missing prices remain null; inspect snapshot completeness and "
            "freshness. Bids are observations, not a live order book."
        ),
        "returns": [
            "Symbol", "Event ID", "YES Last", "NO Last", "YES Last Size", "NO Last Size",
            "Volume", "Open Interest", "Session", "Received At",
        ],
        "rules": _RULES_STANDARD,
        "tags": {"prediction", "read", "snapshot"},
    },
    "get_prediction_order_updates": {
        "title": "Get Prediction Order Updates",
        "description": (
            "Read a bounded order snapshot for account_id and optionally observe versioned "
            "updates for a finite window. Compare versions per orderId; reconnect with a fresh "
            "snapshot. This is not a continuous subscription. Orders closed before the current "
            "trading day require order history."
        ),
        "returns": [
            "Order ID", "Symbol", "Contract", "Outcome", "Side", "Order Type", "Submitted Qty",
            "Working Qty", "Submitted Price", "Working Price", "Filled Qty", "Remaining Qty",
            "Average Fill", "Time in Force", "State", "Pending Action", "Certainty", "Updated At",
        ],
        "rules": _RULES_WITH_ACCOUNT_ID,
        "tags": {"prediction", "read", "snapshot", "account-scoped"},
    },
    "get_prediction_positions": {
        "title": "Get Prediction Positions",
        "description": (
            "Read a bounded open-position snapshot for account_id and optionally observe "
            "versioned updates for a finite window. Positions net by symbol; apply only higher "
            "versions, including zero-quantity closure. Optional valuation is derived, not a "
            "booked value."
        ),
        "returns": [
            "Symbol", "Contract", "Outcome", "Quantity", "Cost", "Average Price", "Realized P&L",
            "Contract State", "Updated At",
        ],
        "rules": _RULES_WITH_ACCOUNT_ID,
        "tags": {"prediction", "read", "snapshot", "account-scoped"},
    },

    # ----- prediction account, reference (tools_prediction_orders / _reference) -----
    "list_prediction_categories": {
        "title": "List Prediction Categories",
        "description": (
            "List the active prediction-market category tree. Use each returned path unchanged "
            "as search_prediction_markets.category; repeated leaf names are not identifiers."
        ),
        "returns": [
            "Name", "Path", "Parent Path", "Depth",
        ],
        "rules": _RULES_STANDARD,
        "tags": {"prediction", "read"},
    },
    "get_prediction_election_map": {
        "title": "Get Election Prediction Map",
        "description": (
            "Read the 2026 election map with national control markets and complete state "
            "races. Large results paginate by whole state from one pinned snapshot; repeat the "
            "same filters with pagination.next_cursor. Prices can lag and do not declare an "
            "election winner."
        ),
        "returns": [
            "State", "Office", "District", "Race", "Event ID", "Candidate", "Party", "YES Price", "24h Change", "Leader", "Status",
        ],
        "rules": _RULES_WITH_PAGINATION,
        "tags": {"prediction", "read", "snapshot", "events", "paginated"},
    },
    "list_prediction_orders": {
        "title": "List Prediction Orders",
        "description": (
            "Read an account's open orders and current trading-day activity. The trading day "
            "rolls at 17:00 America/Chicago. Required: `account_id`. Follow the opaque cursor "
            "for further pages."
        ),
        "returns": [
            "Order ID", "Symbol", "Contract", "Outcome", "Side", "Order Type", "Submitted Qty", "Working Qty", "Submitted Price", "Working Price", "Filled Qty", "Remaining Qty", "Average Fill", "Time in Force", "State", "Pending Action", "Certainty", "Updated At",
        ],
        "rules": _RULES_WITH_ACCOUNT_ID,
        "tags": {"prediction", "read", "paginated", "account-scoped"},
    },
    "list_prediction_order_history": {
        "title": "List Prediction Order History",
        "description": (
            "Read an account's historical prediction orders. Required: `account_id`. "
            "Creation-time from is inclusive and to is exclusive. Follow the opaque cursor; "
            "placed_by optionally filters the placing user."
        ),
        "returns": [
            "Order ID", "Symbol", "Contract", "Outcome", "Side", "Order Type", "Submitted Qty", "Working Qty", "Submitted Price", "Working Price", "Filled Qty", "Remaining Qty", "Average Fill", "Time in Force", "State", "Pending Action", "Certainty", "Updated At",
        ],
        "rules": _RULES_WITH_ACCOUNT_ID,
        "tags": {"prediction", "read", "historical", "paginated", "account-scoped"},
    },
    "get_prediction_order": {
        "title": "Get Prediction Order",
        "description": (
            "Read one account order with fills and version-ordered history. Required: "
            "`account_id`, `order_id`. Keep submitted terms separate from working terms and "
            "inspect certainty, pending action, rejected requests and busted fills."
        ),
        "returns": [
            "Order ID", "Symbol", "Contract", "Outcome", "Side", "Order Type", "Submitted Qty", "Working Qty", "Submitted Price", "Working Price", "Filled Qty", "Remaining Qty", "Average Fill", "Time in Force", "State", "Pending Action", "Certainty", "Updated At",
        ],
        "rules": _RULES_WITH_ACCOUNT_ID,
        "tags": {"prediction", "read", "paginated", "account-scoped"},
    },
    "get_prediction_mass_cancel": {
        "title": "Get Mass Cancel Status",
        "description": (
            "Read the venue's response to one account mass-cancel request. Required: "
            "`account_id`, `mass_cancel_id`. Acceptance does not establish that each matching "
            "order canceled."
        ),
        "returns": [
            "Request ID", "Scope", "Symbol", "Outcome", "Status", "Affected Count", "Requested By", "Created At", "Sent At", "Answered At", "Reject Reason",
        ],
        "rules": _RULES_WITH_ACCOUNT_ID,
        "tags": {"prediction", "read", "account-scoped"},
    },
    "list_prediction_mass_cancels": {
        "title": "List Mass Cancel Requests",
        "description": (
            "List an account's mass-cancel requests, newest first, with cursor pagination. "
            "Required: `account_id`."
        ),
        "returns": [
            "Request ID", "Scope", "Symbol", "Outcome", "Status", "Affected Count", "Requested By", "Created At", "Sent At", "Answered At", "Reject Reason",
        ],
        "rules": _RULES_WITH_ACCOUNT_ID,
        "tags": {"prediction", "read", "paginated", "account-scoped"},
    },
    "place_prediction_order": {
        "title": "Place Prediction Order",
        "annotations": {"destructiveHint": True, "idempotentHint": True, "openWorldHint": True},
        "description": (
            "Submit a prediction order with an explicit outcome and a stable idempotency_key. "
            "Required: `account_id`. HTTP 202 is submission, not venue acceptance. Reconcile "
            "uncertain outcomes; retries must reuse the same key and terms.\n"
            + _order_confirmation_rule("sends a prediction-market order")
        ),
        "returns": [
            "Order ID", "Symbol", "Contract", "Outcome", "Side", "Order Type", "Submitted Qty", "Working Qty", "Submitted Price", "Working Price", "Filled Qty", "Remaining Qty", "Average Fill", "Time in Force", "State", "Pending Action", "Certainty", "Updated At",
        ],
        "rules": _RULES_WITH_ACCOUNT_ID,
        "tags": {"prediction", "mutating", "account-scoped"},
    },
    "replace_prediction_order": {
        "title": "Change Prediction Order",
        "annotations": {"destructiveHint": True, "idempotentHint": False, "openWorldHint": True},
        "description": (
            "Request changed terms on an account's working prediction order. Required: "
            "`account_id`, `order_id`. Omitted terms stay unchanged; quantity is the new total. "
            "The venue's confirmation arrives asynchronously. Read back before retrying "
            "uncertainty.\n"
            + _order_confirmation_rule("changes the terms of a working prediction-market order")
        ),
        "returns": [
            "Order ID", "Symbol", "Contract", "Outcome", "Side", "Order Type", "Submitted Qty", "Working Qty", "Submitted Price", "Working Price", "Filled Qty", "Remaining Qty", "Average Fill", "Time in Force", "State", "Pending Action", "Certainty", "Updated At",
        ],
        "rules": _RULES_WITH_ACCOUNT_ID,
        "tags": {"prediction", "mutating", "account-scoped"},
    },
    "cancel_prediction_order": {
        "title": "Cancel Prediction Order",
        "annotations": {"destructiveHint": True, "idempotentHint": True, "openWorldHint": True},
        "description": (
            "Request full cancellation of one account order. Required: `account_id`, "
            "`order_id`. HTTP 202 means pending cancellation; fills may race the request. Read "
            "back an uncertain result before retrying.\n"
            + _order_confirmation_rule("cancels a working prediction-market order")
        ),
        "returns": [
            "Order ID", "Symbol", "Contract", "Outcome", "Side", "Order Type", "Submitted Qty", "Working Qty", "Submitted Price", "Working Price", "Filled Qty", "Remaining Qty", "Average Fill", "Time in Force", "State", "Pending Action", "Certainty", "Updated At",
        ],
        "rules": _RULES_WITH_ACCOUNT_ID,
        "tags": {"prediction", "mutating", "account-scoped"},
    },
    "mass_cancel_prediction_orders": {
        "title": "Mass Cancel Prediction Orders",
        "annotations": {"destructiveHint": True, "idempotentHint": False, "openWorldHint": True},
        "description": (
            "Request cancellation of an account's working orders. Required: `account_id`. "
            "Omitted symbol means every working order; outcome requires symbol. The venue "
            "answers the request and cancels individual orders separately.\n"
            + _order_confirmation_rule(
                "cancels every matching working prediction-market order (all of them when "
                "symbol is omitted)"
            )
        ),
        "returns": [
            "Request ID", "Scope", "Symbol", "Outcome", "Status", "Affected Count", "Requested By", "Created At", "Sent At", "Answered At", "Reject Reason",
        ],
        "rules": _RULES_WITH_ACCOUNT_ID,
        "tags": {"prediction", "mutating", "account-scoped"},
    },

    # ----- tools_prediction.py -----
    "get_prediction_historical_data": {
        "title": "Get Prediction Price History",
        "description": (
            "Retrieve tick-level price history for ONE prediction-market "
            "contract symbol (e.g. \"HORC_1126_Republican\", \"UNR_0826_4.3\"). "
            "Each contract trades Yes/No shares priced 0-1: the Yes price is "
            "the market-implied probability of the outcome (0.46 = about a "
            "46% chance), not a forecast. Yes + No is about 1.00 and can be "
            "1.01.\n"
            "Required: `symbol` (from `search_prediction_markets` or "
            "`get_prediction_event_contracts`). Optional: `from_date` / "
            "`to_date` (RFC3339, YYYY-MM-DD, or Unix seconds/ms; a bare "
            "`to_date` includes that whole UTC day) and `limit`.\n"
            "`limit` returns only the OLDEST N ticks in the window, so it "
            "never answers \"what are the odds now\": omit it and pass "
            "last_n=1, or read `summary.latest_yes`. Without `limit` the tool "
            "fetches the whole window, paging past the upstream 10,000-tick "
            "cap (up to 50,000 ticks). The payload's `summary` covers the "
            "fetched window before any filter: latest_yes, latest_no, "
            "latest_at, first_yes, change_yes, high_yes, low_yes, "
            "total_quantity, ticks_in_window, window_complete. When "
            "window_complete is false the window was cut short and latest_* "
            "is NOT the current price: pass a later from_date. Timestamps are "
            "UTC. The table keeps at most the newest 500 ticks and sets "
            "`truncated` beyond that; use interval or last_n for long windows.\n"
            "For 2-5 symbols in one call (e.g. Democratic vs Republican on "
            "the same race) use `get_prediction_historical_data_batch`.\n"
            "\n"
            + _FILTERS_HEADER
            + _filter_lines("yes_price", "float", "Yes price", _NUMERIC_BOUNDS, bare=False)
            + _filter_lines("quantity", "int", "Trade size", ("min",), bare=False)
            + "  interval (str) — Allowed: raw | hour | day | week (default raw). Keeps the "
            "last tick in each UTC bucket, a close series for charting. Example: \"day\"\n"
            "  last_n (int) — Keep only the N most recent ticks, applied after the filters "
            "above. last_n=1 gives the current odds. Example: 1"
        ),
        "returns": ["Symbol", "Timestamp", "Yes Price", "No Price", "Quantity"],
        "rules": _RULES_CHART_HINTS,
        "tags": {"historical", "prediction", "read"},
    },
    "get_prediction_historical_data_batch": {
        "title": "Get Prediction Price History (Batch)",
        "description": (
            "Retrieve tick-level price history for 2-5 prediction-market "
            "contract symbols in ONE call. Pass them comma-separated (e.g. "
            "\"HORC_1126_Republican,HORC_1126_Democratic\"); more than 5 is "
            "rejected, so split larger lists. The Yes price is the "
            "market-implied probability of each outcome, not a forecast.\n"
            "The result is one flat time-series table with a Symbol column, "
            "ready to chart as a multi-series line (e.g. Democratic Yes vs "
            "Republican Yes for the same race). `from_date` / `to_date` "
            "(RFC3339, YYYY-MM-DD, or Unix seconds/ms) and `limit` apply "
            "IDENTICALLY to every symbol, and the filters below apply per "
            "symbol (last_n=1 gives each symbol's current odds).\n"
            "`limit` returns only the OLDEST N ticks, so omit it and use "
            "last_n or `summary` for current odds. Without `limit` each "
            "symbol's window is fetched whole, paging past the upstream "
            "10,000-tick cap (up to 50,000 ticks). `summary` is a list with "
            "one entry per symbol, in request order, over each fetched window "
            "before any filter: latest_yes, latest_no, latest_at, first_yes, "
            "change_yes, high_yes, low_yes, total_quantity, ticks_in_window, "
            "window_complete (false = cut short, latest_* is NOT current: pass "
            "a later from_date). Timestamps are UTC. The table keeps at most "
            "the newest 500 ticks across all symbols and sets `truncated` "
            "beyond that.\n"
            "For a single symbol, use `get_prediction_historical_data`.\n"
            "\n"
            + _FILTERS_HEADER
            + _filter_lines("yes_price", "float", "Yes price", _NUMERIC_BOUNDS, bare=False)
            + _filter_lines("quantity", "int", "Trade size", ("min",), bare=False)
            + "  interval (str) — Allowed: raw | hour | day | week (default raw). Keeps the "
            "last tick in each UTC bucket, per symbol. Example: \"day\"\n"
            "  last_n (int) — Keep only the N most recent ticks per symbol, applied after "
            "the filters above. Example: 1"
        ),
        "returns": ["Symbol", "Timestamp", "Yes Price", "No Price", "Quantity"],
        "rules": _RULES_CHART_HINTS,
        "tags": {"historical", "prediction", "read"},
    },
    "search_prediction_markets": {
        "title": "Search Prediction Markets",
        "description": (
            "Search prediction markets: event contracts on economic releases, "
            "political outcomes and more. Three levels: a base event (\"UNR\", "
            "US unemployment rate, every month), an event (\"UNR_0822\", one "
            "period) and a contract (\"UNR_0822_3.5\", one outcome or strike: "
            "the symbol that trades).\n"
            "Always pass `q` when the user names a market (\"unemployment\", "
            "\"House control 2026\", or a symbol prefix like \"HORC_1126\"); "
            "without it, results start with markets that expired in 2022. "
            "`page` is 1-based; `limit` is the page size (default 20, max "
            "100); `contracts_per_hit` sets how many sample contracts each "
            "events / base-events hit carries (default 3, max 99). The "
            "payload's `pagination` has found, page, per_page and shown.\n"
            "level=contracts returns the columns below; level=events returns "
            "Event ID, Base Event ID, Event, Question, Period, Contracts Found, "
            "Top Contracts; level=base-events returns Base Event ID, "
            "Underlying, Contracts Found, Top Contracts.\n"
            "A hit's `state` / `tradable` do NOT mean the market is still "
            "open: expired contracts keep ACTIVE / true. Confirm with "
            "`get_prediction_event_contracts` (open_only=true) before telling "
            "the user a market is open.\n"
            "Workflow: search, then `get_prediction_event_contracts` for the "
            "outcomes, then `get_prediction_historical_data` (last_n=1) for "
            "current odds.\n"
            "\n"
            + _FILTERS_HEADER
            + "  level (str) — Allowed: contracts | events | base-events (default contracts). "
            "Example: \"events\"\n"
            "  state (str) — State filter, applied upstream (default ACTIVE; \"*\" for all). "
            "Example: \"*\"\n"
            "  base_event_id (str) — Only hits under this base event. Example: \"UNR\"\n"
            "  event_id (str) — Only hits under this event. Example: \"UNR_0826\"\n"
            "  tradable (bool) — Keep only tradable (true) or non-tradable (false) hits."
        ),
        "returns": [
            "Symbol", "Event ID", "Base Event ID", "Question", "Strike",
            "Last Trade Date", "Expiration Date", "State", "Tradable",
        ],
        "rules": _RULES_STANDARD,
        "tags": {"prediction", "read", "search"},
    },
    "get_prediction_event_contracts": {
        "title": "Get Prediction Event Contracts",
        "description": (
            "Get one prediction-market event and every contract (outcome or "
            "strike) in it. Event \"HORC_1126\" (US House control, Nov 2026) "
            "has contracts \"HORC_1126_Republican\" and "
            "\"HORC_1126_Democratic\"; an economic event such as \"UNR_0826\" "
            "has one contract per strike.\n"
            "Required: `event_id` (from `search_prediction_markets` or the "
            "Event ID column of other prediction tools). Returns the contracts "
            "table plus an `event` object: question, period, source agency and "
            "URL, underlying spec, and the expected last-trade, resolution and "
            "payout times. Those expected times are venue-local clock times, "
            "not UTC: never convert them. Condition is how the outcome is "
            "tested against the strike (\">\" greater than, \"==\" equals). "
            "An unknown id returns error NotFound.\n"
            "A contract's `state` / `tradable` stay ACTIVE / true after it "
            "expires, so pass open_only=true before saying a market is open.\n"
            "For prices, pass a Symbol to `get_prediction_historical_data` "
            "(last_n=1 for current odds).\n"
            "\n"
            + _FILTERS_HEADER
            + "  state (str) — Contract state, exact match. Example: \"ACTIVE\"\n"
            "  tradable (bool) — Keep only tradable (true) or non-tradable (false) contracts.\n"
            "  strike (str) — Strike value, exact match (case-insensitive). "
            "Example: \"Republican\"\n"
            + _filter_lines("strike", "float", "Strike", _NUMERIC_BOUNDS, bare=False)
            + "  open_only (bool) — Keep contracts whose last trade date is today (UTC) or "
            "later. Example: true"
        ),
        "returns": [
            "Symbol", "Strike", "Strike Unit", "Condition", "Question",
            "State", "Tradable", "Tick Size", "Min Qty", "Price Low",
            "Price High", "Start Date", "Last Trade Date", "Expiration Date",
        ],
        "rules": _RULES_STANDARD,
        "tags": {"prediction", "read"},
    },
    "get_prediction_base_event": {
        "title": "Get Prediction Base Event",
        "description": (
            "Get a whole prediction-market base event: every period (event) "
            "and every contract under it. \"UNR\" (US unemployment rate) spans "
            "38 monthly events and 256 contracts back to 2022; \"HORC\" (US "
            "House control) spans every election cycle.\n"
            "Required: `base_event_id` (from `search_prediction_markets` with "
            "level=base-events, or the Base Event ID column). Returns one row "
            "per contract, newest last trade date first, plus a `baseEvent` "
            "object (events_total, contracts_total, contracts_matched, "
            "firstSeenAt, lastSyncedAt) and `pagination`: pass "
            "pagination.next_cursor back as `cursor` for the next page. An "
            "unknown id returns error NotFound.\n"
            "For one period prefer `get_prediction_event_contracts`, or "
            "`search_prediction_markets` with base_event_id. Expired contracts "
            "keep state ACTIVE, so pass open_only=true for markets still "
            "trading.\n"
            "\n"
            + _FILTERS_HEADER
            + "  open_only (bool) — Keep contracts whose last trade date is today (UTC) or "
            "later. Example: true\n"
            + _filter_lines(
                "last_trade_date", "str", "Last trade date, YYYY-MM-DD", _DATE_BOUNDS, bare=False
            )
            + "  state (str) — Contract state, exact match. Example: \"ACTIVE\"\n"
            "  tradable (bool) — Keep only tradable (true) or non-tradable (false) contracts.\n"
            + _filter_lines("strike", "float", "Strike", _NUMERIC_BOUNDS, bare=False)
            + "  limit (int) — Rows per page, applied after the filters above (default 50, "
            "max 500). Example: 50\n"
            "  cursor (str) — pagination.next_cursor from the previous response."
        ),
        "returns": [
            "Event ID", "Event", "Period", "Symbol", "Strike", "Condition",
            "Last Trade Date", "Expiration Date", "State", "Tradable",
        ],
        "rules": _RULES_STANDARD,
        "tags": {"paginated", "prediction", "read"},
    },
    "get_us_house_districts": {
        "title": "Get US House Districts",
        "description": (
            "Look up one state's US House congressional districts (119th "
            "Congress apportionment, 435 seats total). Required: `state`, a "
            "two-letter code or full name (e.g. \"CA\" or \"California\"), "
            "any case.\n"
            "Returns the state's full name, two-letter code, number of "
            "districts, and every district code in \"XX-NN\" form (e.g. "
            "\"CA-01\" ... \"CA-52\"); a single-seat state has one \"XX-AL\" "
            "code (Alaska: \"AK-AL\"). The payload root carries the same "
            "values as `state`, `state_code`, `total_districts` and "
            "`districts`. An unknown state returns error ValueError listing "
            "the valid codes.\n"
            "Use this to get a state's valid district codes, or when the user "
            "asks how many districts a state has."
        ),
        "returns": ["Field", "Value"],
        "rules": _RULES_STANDARD,
        "tags": {"prediction", "read"},
    },
}


# ---------------------------------------------------------------------------
# Builder
# ---------------------------------------------------------------------------

DEGRADED_TOOL_NOTES: dict[str, str] = {
    "get_market_breadth": (
        "DEGRADED: the upstream feed is not current. Do not present its values as today's. "
        "Give the Timestamp in the result and say how old it is."
    ),
    "get_net_inflow": (
        "DEGRADED: the upstream feed is not current. Do not present its values as today's. "
        "Give the Timestamp in the result and say how old it is."
    ),
    "get_historical_economic_indicator": (
        "DEGRADED: several series return no rows from this tool. If a series returns no rows, "
        "say it is unavailable from this tool. Do not fill it from memory."
    ),
}


def with_degraded_note(tool_name: str, text: str) -> str:
    """Append the degraded-feed note once; running it again changes nothing."""
    note = DEGRADED_TOOL_NOTES.get(tool_name)
    if not note or note in text:
        return text
    return f"{text.rstrip()}\n\n{note}"


def get_tool_description(tool_name: str) -> str:
    """Build the full MCP tool description from the registry.

    Called once at import time when ``@mcp.tool(description=...)`` is evaluated.
    Raises ``KeyError`` if *tool_name* is not registered — this is intentional
    so that missing entries fail fast at server startup.
    """
    entry = TOOL_REGISTRY[tool_name]

    parts = [entry["description"]]

    if entry["returns"]:
        columns = ", ".join(entry["returns"])
        parts.append(f"\nReturns columns: [{columns}]")

    if tool_name in DEGRADED_TOOL_NOTES:
        parts.append(DEGRADED_TOOL_NOTES[tool_name])  # before the rules block, on purpose

    parts.append(entry["rules"])

    return "\n".join(parts)


# ---------------------------------------------------------------------------
# Tools with dynamic descriptions (not in TOOL_REGISTRY above) — register
# their tag sets only, so the @mcp.tool decorator can still pick them up.
# ---------------------------------------------------------------------------

for _name, _entry in {
    "screen_stocks": {
        "title": "Screen Stocks",
        "tags": {"screening", "read", "search", "paginated"},
    },
    "list_screener_tags": {
        "title": "List Screener Fields",
        "tags": {"screening", "read"},
    },
}.items():
    if _name not in TOOL_REGISTRY:
        TOOL_REGISTRY[_name] = _entry
del _name, _entry


# ---------------------------------------------------------------------------
# Tag vocabulary (closed set — see plan: "Tag Vocabulary")
# ---------------------------------------------------------------------------

_DOMAIN_TAGS = frozenset({
    "accounts", "orders", "equity", "calendar", "market", "stocks",
    "options", "company", "corporate-actions", "economy", "etf",
    "filings", "financials", "indices", "estimates", "news",
    "ownership", "signals", "technical", "transcripts",
    "alternative", "screening", "render", "canvas",
    "prediction", "workflow", "watchlist",
})

_CAPABILITY_TAGS = frozenset({
    "read", "mutating", "realtime", "historical", "snapshot",
    "events", "search", "aggregate", "chart", "paginated",
    "fundamental", "ta", "sentiment", "analyst",
    "options-data", "alt-data", "chain", "account-scoped",
    # Marks a tool kept callable only for a compatibility window, so the
    # deprecation is visible to a model reading the tool list.
    "deprecated",
})

ALLOWED_TAGS = _DOMAIN_TAGS | _CAPABILITY_TAGS


def get_tool_tags(tool_name: str) -> set[str]:
    """Return the tag set for a tool. Empty set if unregistered or untagged.

    Returns a *new* set on every call so the caller can safely mutate it
    without leaking back into the registry.
    """
    return set(TOOL_REGISTRY.get(tool_name, {}).get("tags", set()))


# ---------------------------------------------------------------------------
# Titles and safety hints (MCP tool annotations)
# ---------------------------------------------------------------------------

# The hints a "mutating" entry must state. readOnlyHint is always False for
# them; the spec gives destructiveHint and idempotentHint meaning only when
# readOnlyHint is False, so these are the ones a write tool has to decide.
_WRITE_HINTS = frozenset({"destructiveHint", "idempotentHint", "openWorldHint"})


def get_tool_title(tool_name: str) -> str:
    """Human-readable title shown by MCP clients. ``KeyError`` if the entry has none."""
    return TOOL_REGISTRY[tool_name]["title"]


def get_tool_annotations(tool_name: str) -> ToolAnnotations:
    """MCP tool annotations for a tool, from its registry entry.

    - "read" tools: readOnlyHint True, destructiveHint False, openWorldHint
      False (they only read Aries's own API). OpenAI's plugin guidelines (6.3)
      require all three as explicit booleans on every tool, and want
      destructiveHint False on read-only tools; the MCP spec ignores it there,
      so Claude is unaffected. idempotentHint stays unset (optional for OpenAI).
    - "mutating" tools: readOnlyHint False plus the entry's "annotations",
      which must state exactly destructiveHint, idempotentHint and openWorldHint.

    Raises at import time (server startup) for a tool tagged neither way, or a
    mutating tool whose hints are missing, so no tool ships without them.
    """
    entry = TOOL_REGISTRY[tool_name]
    tags = entry.get("tags", set())
    title = get_tool_title(tool_name)

    if "mutating" in tags:
        hints = entry.get("annotations") or {}
        if set(hints) != _WRITE_HINTS:
            raise ValueError(
                f"{tool_name} is tagged 'mutating', so its registry entry needs "
                f"'annotations' with exactly {sorted(_WRITE_HINTS)}; got {sorted(hints)}."
            )
        return ToolAnnotations(title=title, readOnlyHint=False, **hints)

    if "read" in tags:
        if "annotations" in entry:
            raise ValueError(
                f"{tool_name} is tagged 'read'; its hints are fixed, so remove its "
                "'annotations' entry."
            )
        return ToolAnnotations(
            title=title, readOnlyHint=True, destructiveHint=False, openWorldHint=False
        )

    raise ValueError(
        f"{tool_name} needs a 'read' or 'mutating' tag so its safety hints can be set."
    )


def tool_options(tool_name: str, *, description: str | None = None) -> dict[str, Any]:
    """Keyword arguments for ``@mcp.tool``: description, tags, title and annotations.

    Use as ``@mcp.tool(**tool_options("get_quotes"))``. Pass *description* only
    for a tool whose description is built elsewhere (the screener tools).
    The title is set both as the tool's ``title`` and as ``annotations.title``:
    the MCP spec shows ``title`` first, then ``annotations.title``.
    """
    return {
        "description": get_tool_description(tool_name) if description is None else description,
        "tags": get_tool_tags(tool_name),
        "title": get_tool_title(tool_name),
        "annotations": get_tool_annotations(tool_name),
    }
