"""Viz-JSON formatters for MCP tools output.

This module contains utility functions for formatting API responses
into visualization-friendly JSON formats (tables, charts, etc.).

All formatters now return a structure with:
- table: The viz-json table data
- chartHints: Lean metadata about compatible chart types (or None if no charts apply)

The chartHints structure contains:
- category: The data category (e.g., "distribution", "comparison")
- compatible: List of compatible chart types for the data
- recommended: The recommended chart type for the data
- unit (optional): Value unit for axis labels (e.g., "%", "$")
- seriesField (optional): Grouping dimension for grouped/stacked bars
"""

from internal.transport.mcp.formatters.chart_hints import (
    DataCategory,
    get_chart_hints,
    with_chart_hints,
)
from internal.transport.mcp.formatters.common import (
    convert_quote_to_viz_json,
    convert_historical_bars_to_candlestick_viz_json,
    convert_symbol_info_to_viz_json,
    convert_to_table_format,
)
from internal.transport.mcp.formatters.stocks import (
    format_stocks_last_quote,
    format_stocks_unified_snapshot,
    format_stocks_previous_day,
    format_stocks_open_close,
    format_stocks_grouped,
    format_stocks_aggregates,
)
from internal.transport.mcp.formatters.news import (
    format_news_sentiment,
    format_news_articles,
)
from internal.transport.mcp.formatters.company import (
    format_company_metrics,
    format_peer_companies,
    format_company_executives,
    format_company_profile,
)
from internal.transport.mcp.formatters.corporate_actions import (
    format_dividend_history,
    format_ipo_calendar,
)
from internal.transport.mcp.formatters.earnings import (
    format_mergers_acquisitions_calendar,
    format_conference_calls_calendar,
    format_earnings_calendar,
)
from internal.transport.mcp.formatters.economy import (
    format_inflation_expectations,
    format_inflation,
    format_treasury_yields,
)
from internal.transport.mcp.formatters.estimates import (
    format_price_target,
    format_revenue_estimate,
    format_stock_splits,
    format_earnings_surprises,
    format_eps_estimate,
    format_ebit_estimate,
    format_ebitda_estimate,
    format_upgrade_downgrade,
    format_analyst_insights,
)
from internal.transport.mcp.formatters.etf import (
    format_etf_country_exposure,
    format_etf_sector_exposure,
    format_etf_holdings,
    format_etf_profile,
)
from internal.transport.mcp.formatters.filings import (
    format_filing_similarity_index,
    format_sec_filings,
)
from internal.transport.mcp.formatters.financials import (
    format_short_volume,
    format_short_interest,
    format_financial_ratios,
    format_revenue_breakdown,
    format_financial_statements,
    format_reported_financials,
)
from internal.transport.mcp.formatters.indices import (
    format_indices_chart_bars,
    format_indices_bars,
    format_indices_realtime_values,
    format_indices_list,
    format_indices_groups,
)
from internal.transport.mcp.formatters.market import (
    format_market_status,
    format_market_holidays,
    format_net_inflow,
    format_market_breadth,
    format_search_symbols,
    format_equity_details,
    # search_web disabled.
    # format_web_search_results,
    format_analyst_ratings,
)
from internal.transport.mcp.formatters.options import (
    format_options_chain,
    format_options_contracts,
    format_options_quotes,
    format_options_last_trade,
    format_options_trades,
    format_options_activity,
    format_options_previous_day,
    format_options_open_close,
    format_options_expiry_dates,
    format_options_snapshot_chain,
)
from internal.transport.mcp.formatters.ownership import (
    format_institutional_ownership,
    format_institutional_portfolio,
    format_insider_transactions,
    format_fund_ownership,
    format_ownership_data,
)
from internal.transport.mcp.formatters.signals import format_bull_bear_signals
from internal.transport.mcp.formatters.orders import (
    format_order_result,
    format_quotes,
    format_symbol_info,
    format_historical_bars,
)
from internal.transport.mcp.formatters.accounts import (
    format_user_accounts,
    format_account_positions,
    format_account_balances,
)
from internal.transport.mcp.formatters.equity import (
    format_top_gainers,
    format_top_losers,
    format_most_active,
    format_sector_wise_change,
    format_top_options_gainers,
    format_top_volume_options,
    format_sector_tickers,
)
from internal.transport.mcp.formatters.calendar import (
    format_economics_calendar,
    format_historical_economic_indicator,
)
from internal.transport.mcp.formatters.technical import (
    format_technical_indicator,
    format_aggregate_technical_indicator,
    format_support_resistance,
    format_pattern_recognition,
)
from internal.transport.mcp.formatters.screener import format_screener_results
from internal.transport.mcp.formatters.transcripts import (
    format_list_stock_transcripts,
    format_transcript,
    format_earnings_call_live,
    format_presentation,
)
from internal.transport.mcp.formatters.alternative import (
    format_social_sentiment,
    format_investment_theme,
    format_supply_chain,
    format_stock_esg,
    format_stock_historical_esg,
    format_stock_earnings_quality_score,
    format_covid19_us_data,
    format_fda_advisory_committee_calendar,
    format_stock_uspto_patent,
    format_company_h1b_visa_application,
    format_company_lobbying,
    format_company_usa_spending,
    format_company_congressional_trading,
    format_company_bank_branch,
)

__all__ = [
    # Chart Hints
    "DataCategory",
    "get_chart_hints",
    "with_chart_hints",
    # Common
    "convert_quote_to_viz_json",
    "convert_historical_bars_to_candlestick_viz_json",
    "convert_symbol_info_to_viz_json",
    "convert_to_table_format",
    # Stocks
    "format_stocks_last_quote",
    "format_stocks_unified_snapshot",
    "format_stocks_previous_day",
    "format_stocks_open_close",
    "format_stocks_grouped",
    "format_stocks_aggregates",
    # News
    "format_news_sentiment",
    "format_news_articles",
    # Company
    "format_company_metrics",
    "format_peer_companies",
    "format_company_executives",
    "format_company_profile",
    # Corporate Actions
    "format_dividend_history",
    "format_ipo_calendar",
    # Earnings
    "format_mergers_acquisitions_calendar",
    "format_conference_calls_calendar",
    "format_earnings_calendar",
    # Economy
    "format_inflation_expectations",
    "format_inflation",
    "format_treasury_yields",
    # Estimates
    "format_price_target",
    "format_revenue_estimate",
    "format_stock_splits",
    "format_earnings_surprises",
    "format_eps_estimate",
    "format_ebit_estimate",
    "format_ebitda_estimate",
    "format_upgrade_downgrade",
    "format_analyst_insights",
    # ETF
    "format_etf_country_exposure",
    "format_etf_sector_exposure",
    "format_etf_holdings",
    "format_etf_profile",
    # Filings
    "format_filing_similarity_index",
    "format_sec_filings",
    # Financials
    "format_short_volume",
    "format_short_interest",
    "format_financial_ratios",
    "format_revenue_breakdown",
    "format_financial_statements",
    "format_reported_financials",
    # Indices
    "format_indices_chart_bars",
    "format_indices_bars",
    "format_indices_realtime_values",
    "format_indices_list",
    "format_indices_groups",
    # Market
    "format_market_status",
    "format_market_holidays",
    "format_net_inflow",
    "format_market_breadth",
    "format_search_symbols",
    "format_equity_details",
    # search_web disabled.
    # "format_web_search_results",
    "format_analyst_ratings",
    # Options
    "format_options_chain",
    "format_options_contracts",
    "format_options_quotes",
    "format_options_last_trade",
    "format_options_trades",
    "format_options_activity",
    "format_options_previous_day",
    "format_options_open_close",
    "format_options_expiry_dates",
    "format_options_snapshot_chain",
    # Ownership
    "format_institutional_ownership",
    "format_institutional_portfolio",
    "format_insider_transactions",
    "format_fund_ownership",
    "format_ownership_data",
    # Signals
    "format_bull_bear_signals",
    # Orders
    "format_order_result",
    "format_quotes",
    "format_symbol_info",
    "format_historical_bars",
    # Accounts
    "format_user_accounts",
    "format_account_positions",
    "format_account_balances",
    # Equity
    "format_top_gainers",
    "format_top_losers",
    "format_most_active",
    "format_sector_wise_change",
    "format_top_options_gainers",
    "format_top_volume_options",
    "format_sector_tickers",
    # Calendar
    "format_economics_calendar",
    "format_historical_economic_indicator",
    # Technical
    "format_technical_indicator",
    "format_aggregate_technical_indicator",
    "format_support_resistance",
    "format_pattern_recognition",
    # Screener
    "format_screener_results",
    # Transcripts
    "format_list_stock_transcripts",
    "format_transcript",
    "format_earnings_call_live",
    "format_presentation",
    # Alternative Data
    "format_social_sentiment",
    "format_investment_theme",
    "format_supply_chain",
    "format_stock_esg",
    "format_stock_historical_esg",
    "format_stock_earnings_quality_score",
    "format_covid19_us_data",
    "format_fda_advisory_committee_calendar",
    "format_stock_uspto_patent",
    "format_company_h1b_visa_application",
    "format_company_lobbying",
    "format_company_usa_spending",
    "format_company_congressional_trading",
    "format_company_bank_branch",
]
