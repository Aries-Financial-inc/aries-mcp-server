"""Reviewed compact descriptions for the primary MCP tool surface.

Used only when MCP_COMPACT_TOOL_DESCRIPTIONS_ENABLED is on (see schema_slim).
Tools without an entry keep their registry description. These strings replace only core prose after filter documentation has
been moved into its input schema. Tool-specific rules, order return fields,
and any filter paragraph that could not be parsed remain attached by
``schema_slim``. The central registry is deliberately unchanged, so the full
descriptions remain the source of truth.

Entries are reviewed against THIS registry; when you edit a tool's core prose
in tool_description_registry.py, update its entry here too.
"""


# Trading and destructive tools keep their registry prose verbatim (the
# confirmation rules, "EXECUTES IMMEDIATELY", the exact-name delete rules).
# schema_slim still applies the structural steps to them.
VERBATIM_TOOLS = frozenset({
    "place_order",
    "preview_order",
    "update_order",
    "cancel_order",
    "place_prediction_order",
    "replace_prediction_order",
    "cancel_prediction_order",
    "mass_cancel_prediction_orders",
    "delete_watchlist",
})

# Only tools whose registry core prose matches the reviewed entry are listed.
# Every other tool keeps its full registry description when the pass runs
# (schema_slim falls back to it), so a missing entry drops nothing.
PRIMARY_TOOL_DESCRIPTIONS: dict[str, str] = {
    "update_watchlist": """\
Rename a watchlist (name maximum 12 characters) and/or add or remove symbols; provide at
least one change. Symbol edits are deltas, so send only symbols to add/remove, not the complete
watchlist. Unknown or duplicate additions are skipped and reported.""",
    "get_options_contracts": """\
Get option contract symbols for an underlying and one expiry.
The date parameter is a required expiry date in YYYY-MM-DD format; pass it directly when known. For the contract universe across expiries use
get_options_chain without expiry_date. Call get_options_expiry_dates first only to resolve a
named month/week. Use returned OCC symbols with get_options_open_close, get_options_trades,
get_options_last_trade, or get_options_quotes. For a richer IV/delta chain snapshot, use
get_options_chain.""",
    "create_watchlist": """\
Create a watchlist whose name is at most 12 characters. Unknown symbols are skipped and
reported; valid symbols are saved. The response includes the new numeric watchlist ID.""",
    "get_options_chain": """\
Get an option-chain snapshot with IV, delta, bid/ask, open interest, and volume. Without
expiry_date, the nearest listed expiry is returned: strikes within +/-15% of spot, nearest the
money first, up to 100 rows (limit). Pass expiry_date to see another expiry; use
get_options_contracts for the full contract list of one expiry. Call get_options_expiry_dates
first only to resolve a user-named month/week to YYYY-MM-DD. The table has no gamma, theta, vega
or rho. Also asked as: "Options IV".""",
    "search_symbols": """\
Search stocks, ETFs, and options by query; equities support prefix search and options
chains use dot-prefix search. A row with live price and volume is currently trading on its
named exchange and should be treated as a current listing. Each row's description belongs only to that row's symbol; never attribute one row's description to another. A stock row naming the company asked about (common or ordinary shares, not warrants or units) is that company's listing; ETF, index and option rows may mention a company without being its stock.""",
    "get_sector_tickers": """\
List symbols in one sector: ENERGY&TRANSPORTATION, FINANCE,
INDUSTRIALAPPLICATIONSANDSERVICES, LIFESCIENCES, MANUFACTURING, REALESTATE&CONSTRUCTION,
TECHNOLOGY, or TRADE&SERVICES. Use screen_stocks for screening conditions.
Sector names here are not the screen_stocks sector values. If a sector returns no rows, say so.
Do not build the list another way.""",
    "get_insider_transactions": """\
Get insider purchases, sales, and option exercises. Paginate with page/page_size. Use
transaction_date_from/to for trade dates or filing_date_from/to for SEC filing dates.""",
    "get_account_balances": "Get current account balances.",
    "get_aggregate_technical_indicator": "Get consensus buy/sell signals from moving averages, RSI, MACD, and "
        "other technical indicators.",
    "get_analyst_insights": "Get analyst ratings, summaries, recommendations, and investment "
        "perspectives for stocks.",
    "get_analyst_ratings": "Get stock analyst ratings, price targets, upgrades, downgrades, and "
        "recommendation changes.",
    "get_bull_bear_signals": "Get AI-generated bullish or bearish investment arguments for stocks.",
    "get_company_congressional_trading": "Get congressional stock trades disclosed by company between YYYY-MM-DD "
        "dates. Also asked as: \"Congress Stock Trades\", \"politicians buying\".",
    "get_company_lobbying": "Get a company's lobbying expenditures between YYYY-MM-DD dates.",
    "get_company_metrics": "Get company metrics as Metric/Value rows. metric is required: all, price, valuation, or margin. Quick ratios such as P/E, market cap, dividend yield, margins and ROE.",
    "get_company_profile": "Get company profile data: full description, business model, sector and HQ. For P/E, market cap or other ratios use get_company_metrics.",
    "get_company_usa_spending": "Get U.S. federal contract awards to a company between YYYY-MM-DD dates. Also asked as: \"Government Contracts\", \"defense spending\".",
    "get_conference_calls_calendar": "Get earnings-call schedules, dial-in details, and webcast links.",
    "get_covid19_us_data": "Get US COVID-19 cases and deaths by state.",
    "get_earnings_calendar": "Get earnings dates, expected EPS and revenue, and confirmed reporting "
        "times.",
    "get_earnings_surprises": "Get historical actual-versus-estimated earnings surprises, including "
        "beats and misses. Newest period first by default; sort_order=asc gives oldest first.",
    "get_ebit_estimate": "Get analyst EBIT estimates by period.",
    "get_ebitda_estimate": "Get annual or quarterly analyst EBITDA estimates.",
    "get_economics_calendar": "Get one day's economic releases, including GDP, inflation, employment, "
        "and Fed events; date is YYYY-MM-DD.",
    "get_eps_estimate": "Get quarterly or annual analyst EPS consensus estimates and revision "
        "trends.",
    "get_equity_details": "Get real-time prices, fundamentals, profiles, and financial statistics "
        "for one or more equity symbols.",
    "get_etf_country_exposure": "Get an ETF's percentage allocation by country or region.",
    "get_etf_holdings": "Get ETF holdings with portfolio weights and share counts.",
    "get_etf_profile": "Get an ETF's AUM, expense ratio, tracking index, and investment "
        "strategy.",
    "get_etf_sector_exposure": "Get an ETF's percentage allocation by industry sector.",
    "get_fda_advisory_committee_calendar": "Get FDA advisory committee meeting dates. Also asked as: \"biotech catalyst\".",
    "get_filing_similarity_index": "Compare current and prior SEC filings by similarity score to flag "
        "material disclosure changes.",
    "get_financial_ratios": "Get liquidity, profitability, leverage, and efficiency ratios for "
        "companies.",
    "get_fund_ownership": "Get mutual-fund and ETF holders of a security, including position "
        "amounts.",
    "get_institutional_ownership": "Get institutions holding a security and their stake percentages.",
    "get_investment_theme": "Get stocks in an investment theme.",
    "get_ipo_calendar": "Get upcoming and historical IPO dates, prices, and offering sizes; date "
        "defaults span the prior 30 days through today.",
    "get_market_breadth": "Get market breadth: advancers versus decliners, unchanged stocks, total symbols, "
        "and the advancer-to-decliner ratio.",
    "get_market_holidays": "Get US market holidays and early-close dates. US market only; there is no "
        "exchange argument.",
    "get_market_status": "Get the current US market status: open, closed, pre-market, or after-hours. "
        "Covers all US exchanges as one market; there is no exchange argument and no "
        "other market. Session is pre-market, regular or post-market, and empty when "
        "closed. As Of (ET) is the upstream reading time, cached up to 5 minutes. "
        "\"No market status data available\" means no reading, not that the market is "
        "closed.",
    "get_mergers_acquisitions_calendar": "Get M&A announcements and terms for a YYYY-MM-DD range. Filter by "
        "comma-separated tickers, deal status, or minimum USD value; supports "
        "paging.",
    "get_most_active": "Get the session's most actively traded stocks by volume.",
    "get_net_inflow": "Get net inflows. Also asked as: \"Money Flow\".",
    "get_news": "Get news filtered by comma-separated stock symbols or topics. Topics: market, earnings, economy, technology, healthcare, energy, finance.",
    "get_news_sentiment": "Get news buzz, bullish/bearish percentages, and article sentiment for a "
        "stock.",
    "get_options_expiry_dates": "List expiry dates for an options symbol. Use only to resolve a "
        "user-named month or week to YYYY-MM-DD; call get_options_chain directly "
        "for pricing, strike scans, delta, or IV because it covers all expiries "
        "by default.",
    "get_options_last_trade": "Get the latest price, size, and time for a full OCC option symbol (for "
        "example, O:AAPL250418C00200000). If already known, call directly; use "
        "get_options_contracts only when you need to discover it for a specific "
        "expiry.",
    "get_options_open_close": "Get an option contract's daily open and close. Pass the full OCC symbol "
        "(for example, `O:AAPL250418C00200000`) as `ticker`. If already known, call "
        "directly; use `get_options_contracts` only when you need to discover it for "
        "a specific expiry.",
    "get_options_previous_day": "Get prior-day OHLCV and adjusted prices for an OCC option ticker.",
    "get_options_trades": "Get timestamped option trades with conditions, exchange, and participant"
        " times. Pass the full OCC symbol (for example, `O:AAPL250418C00200000`) "
        "as `ticker`. If already known, call directly; use `get_options_contracts` "
        "only when you need to discover it for a specific expiry.",
    "get_ownership_data": "Get a security's institutional, insider, and retail ownership stakes and"
        " changes.",
    "get_pattern_recognition": "Get detected chart patterns such as head-and-shoulders, triangles, and "
        "double tops or bottoms.",
    "get_peer_companies": "Get a symbol's peer companies as ticker symbols only — no names, "
        "prices or market caps. Pass the symbols to get_equity_details or "
        "get_financial_ratios to compare them.",
    "get_presentation": "Get stock investor presentations.",
    "get_price_target": "Get consensus, high, low, and individual analyst price targets for a "
        "stock.",
    "get_quotes": "Get current multi-symbol bid/ask, last trade, volume, and change "
        "metrics; data may be real-time or delayed by subscription.",
    "get_reported_financials": "Get unstandardized, as-reported SEC XBRL financials.",
    "get_revenue_breakdown": "Get company revenue split by product line, geographic region, and "
        "business unit.",
    "get_revenue_estimate": "Get quarterly or annual analyst revenue consensus estimates and revision"
        " trends.",
    "get_sector_wise_change": "Get average percentage change and performance metrics by market sector. "
        "It has no date parameter. It shows the current session or the last close. The result has "
        "no date or session field, so do not give a date for it. Returns all equity sectors and "
        "takes no sector argument; limit caps how many are returned.",
    "get_social_sentiment": "Get stock social-media sentiment.",
    "get_stock_earnings_quality_score": "Get annual or quarterly earnings-quality scores. Also asked as: \"accounting risk\".",
    "get_stock_historical_esg": "Get a stock's ESG-score history.",
    "get_stock_splits": "Get historical stock splits with execution dates, ratios, and forward, "
        "reverse, or stock-dividend types.",
    "get_stock_uspto_patent": "Get a company's USPTO patent filings within a date range.",
    "get_stocks_last_quote": "Get a stock's latest NBBO bid/ask prices, sizes, and exchanges.",
    "get_stocks_open_close": "Get a stock's open, close, pre-market, and after-hours prices for a "
        "YYYY-MM-DD date.",
    "get_stocks_previous_day": "Get a stock's previous trading day's OHLCV, optionally adjusted for "
        "splits.",
    "get_stocks_unified_snapshot": "Get paginated stock or option snapshots. `type='stocks'` returns FMV, "
        "session, and quotes; `type='options'` returns delta, IV, break-even, "
        "and contract details. Use `next` and ticker-range filters.",
    "get_support_resistance": "Get support and resistance price levels calculated from historical price"
        " and volume.",
    "get_symbol_information": "Get a symbol's charting metadata.",
    "get_top_gainers": "Get stocks with the session's largest percentage gains, including price,"
        " volume, and volatility.",
    "get_top_losers": "Get the session's largest percentage-declining stocks.",
    "get_top_options_gainers_stocks": "Get stock option contracts gaining over 20%, optionally filtered by "
        "volume or sector.",
    "get_top_volume_options_etfs": "Get ETF option contracts with the highest trading volume.",
    "get_top_volume_options_stocks": "Get the highest-volume stock option contracts.",
    "get_transcript": "Get full earnings-call transcript text by ID. The id comes from the ID "
        "column of list_stock_transcripts and cannot be built from a ticker.",
    "get_upgrade_downgrade": "Get analyst upgrades, downgrades, initiations, and reiterations for a "
        "stock.",
    "get_watchlist": "Get a watchlist by numeric ID.",
    "get_watchlists": "List the authenticated user's watchlists. Call first when the user names a watchlist, to resolve its numeric id before get_watchlist, update_watchlist or delete_watchlist.",
}
