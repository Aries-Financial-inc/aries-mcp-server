"""MCP Tools for Finance.dev API.

This module registers all Finance API tools with the MCP server.
Tools are organized into separate modules by domain for better maintainability.
"""

# Import all tool modules to register them with the MCP server
# Each module imports the mcp server instance and registers its tools using @mcp.tool()

# Common utilities (must be imported first)
from . import tools_common

# Equity tools (top gainers, losers, most active, sector analysis)
from . import tools_equity

# Options tools (expiry dates, contracts, trades, quotes)
from . import tools_options

# Calendar tools (economics, earnings, conference calls, M&A)
from . import tools_calendar

# Economy tools (inflation, treasury yields)
from . import tools_economy

# Market tools (status, holidays, search, web search, analytics)
from . import tools_market

# Accounts tools (user accounts, positions, balances)
from . import tools_accounts

# Watchlist tools (create, list, read, update, delete user watchlists)
from . import tools_watchlist

# Orders tools (place, update, cancel, preview orders, chart data)
from . import tools_orders

# Company tools (profile, executives, peers, metrics)
from . import tools_company

# Ownership tools (ownership data, fund, insider, institutional)
from . import tools_ownership

# Financials tools (reported financials, statements, ratios, short interest)
from . import tools_financials

# Filings tools (SEC filings, similarity index)
from . import tools_filings

# Corporate actions tools (IPO calendar, dividends)
from . import tools_corporate_actions

# Stock estimates tools (price targets, upgrades, EPS, revenue estimates)
from . import tools_estimates

# News tools (news sentiment, news articles)
from . import tools_news

# ETF tools (profile, holdings, sector/country exposure)
from . import tools_etf

# Technical analysis tools (patterns, support/resistance, indicators)
from . import tools_technical

# Signals tools (bull/bear signals)
from . import tools_signals

# Indices tools (groups, list, search, realtime values, bars)
from . import tools_indices

# Stocks tools (aggregates, open/close, previous day, snapshots, quotes)
from . import tools_stocks

# Screener tools (screen_stocks, list_screener_tags)
from . import tools_screener
from . import tools_transcripts
from . import tools_alternative

# Prediction tools: markets, US House districts, streams (live prices, order
# updates, positions) and account orders. Hidden at startup unless
# PRIMARY_PREDICTION_TOOLS_ENABLED — see app/main.py.
from . import tools_prediction
from . import tools_prediction_orders  # noqa: F401
from . import tools_prediction_reference  # noqa: F401
from . import tools_prediction_streams  # noqa: F401

# Re-export common utilities for backwards compatibility
from .tools_common import (
    api_request,
    get_client,
    get_credentials_from_context,
    # search_web disabled.
    # TAVILY_AVAILABLE,
    logger,
)

# Tool description compaction (MUST stay last): every module above has
# registered its tools, so the whole catalog can be rewritten in one pass.
# No-op unless MCP_COMPACT_TOOL_DESCRIPTIONS_ENABLED — see schema_slim.py.
from .schema_slim import slim_tool_schemas
from .server import mcp as _mcp

slim_tool_schemas(_mcp)
