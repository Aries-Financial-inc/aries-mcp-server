<p align="center">
  <img src="https://finance.dev/favicon.svg" alt="Aries MCP logo" width="72">
</p>

# Aries MCP Server

**The official MCP server from Aries. Research and trade stocks, ETFs, options, and prediction markets in plain English from Claude, ChatGPT, Perplexity, Cursor, and other AI apps.**

[![Docs](https://img.shields.io/badge/Docs-finance.dev-0A66C2)](https://finance.dev/mcp-server)
[![Tools](https://img.shields.io/badge/Tools-about_150-0A66C2)](https://finance.dev/mcp-server/tools)
[![MCP Registry](https://img.shields.io/badge/MCP_Registry-com.aries%2Fmcp-0A66C2)](https://registry.modelcontextprotocol.io/v0/servers?search=com.aries)
![Transport](https://img.shields.io/badge/Transport-Streamable_HTTP-555555)
![Sign-In](https://img.shields.io/badge/Sign--In-OAuth_2.1-555555)

Aries MCP is a remote [Model Context Protocol](https://modelcontextprotocol.io) (MCP) server built and run by [Aries](https://aries.com). It connects AI assistants to the stock market and to your Aries brokerage account. Ask "How is the stock market today?" or "Buy 10 shares of AMZN with a limit at $180," and your AI uses Aries tools to get real-time market data, do the research, and place the trade once you say yes.

There is nothing to install and no API key to copy. Add one URL to your AI app and sign in with your Aries account:

```text
https://mcp.aries.com/mcp
```

## At a Glance

| | |
|---|---|
| **Server URL** | `https://mcp.aries.com/mcp` |
| **Type** | Remote MCP server, Streamable HTTP transport |
| **Sign-In** | OAuth 2.1 with PKCE and dynamic client registration. No API key or Client ID, except in Microsoft Copilot Studio. |
| **Works With** | Claude (Claude.ai, Claude Desktop, Claude mobile, Claude Code), ChatGPT, Perplexity, Cursor, Microsoft Copilot Studio, and any MCP client that supports remote servers with OAuth |
| **You Can Trade** | Stocks, ETFs, options (single contracts and spreads with 2 to 4 legs), and prediction markets |
| **Market Data** | Real-time and historical prices for stocks, ETFs, indices, and options, plus fundamentals, SEC filings, earnings calls, news sentiment, and economic data |
| **Paper Trading** | Yes, with an Aries simulation account |
| **Tools** | About 150 ([full list](https://finance.dev/mcp-server/tools)) |
| **MCP Registry** | `com.aries/mcp` |
| **Made By** | Aries (Aries Financial Inc.) |
| **Docs** | [finance.dev/mcp-server](https://finance.dev/mcp-server) |

Aries MCP is also known as Finance.dev MCP. [Finance.dev](https://finance.dev) is the Aries developer platform, so both names mean the same server.

## Table of Contents

- [Connect in 3 Steps](#connect-in-3-steps)
- [Setup by App](#setup-by-app)
- [What You Can Do](#what-you-can-do)
- [Example Prompts](#example-prompts)
- [Available Tools](#available-tools)
- [How Trading Works](#how-trading-works)
- [Security and Privacy](#security-and-privacy)
- [FAQ](#faq)
- [Troubleshooting](#troubleshooting)
- [Run It Yourself](#run-it-yourself)
- [Disclosures](#disclosures)
- [Support](#support)

## Connect in 3 Steps

1. **Add Aries.** In your AI app, add a custom connector (or MCP server) with the URL `https://mcp.aries.com/mcp`.
2. **Sign in.** Click **Connect**. Sign in to Aries and click **Allow**.
3. **Ask.** Try: "What's in my Aries portfolio?"

You need an Aries account. Trades and portfolio questions use that account.

## Setup by App

### Claude (Claude.ai, Claude Desktop, and Claude Mobile)

1. On [claude.ai](https://claude.ai) or in Claude Desktop, go to **Settings** > **Connectors** and click **Add custom connector**. Enter the name `Aries` and the URL `https://mcp.aries.com/mcp`, then click **Add**. Leave **Advanced settings** empty.
2. Click **Connect** next to Aries. Sign in to Aries and click **Allow**.
3. In a new chat, try: "What's in my Aries portfolio?"

A connector you add once works on the web, in Claude Desktop, and in the Claude mobile app. On your phone, tap the tools button in the chat box and turn on **Aries**. On a Claude Team or Enterprise plan, an owner may need to add Aries under **Organization settings** > **Connectors** first.

Guides: [Claude.ai](https://finance.dev/mcp-server/claude-web) · [Claude Desktop](https://finance.dev/mcp-server/claude-desktop) · [Claude Mobile](https://finance.dev/mcp-server/claude-mobile)

### Claude Code

1. Run this in your terminal. `--scope user` adds Aries to every project.

   ```bash
   claude mcp add --transport http --scope user aries https://mcp.aries.com/mcp
   ```

2. Start Claude Code and run `/mcp`. Pick **aries**, then **Authenticate**. Sign in to Aries in your browser and click **Allow**.
3. Try: "What's in my Aries portfolio?"

If you prefer JSON, add this to `mcpServers` in `~/.claude.json` (all projects) or `.mcp.json` (one project):

```json
{
  "mcpServers": {
    "aries": {
      "type": "http",
      "url": "https://mcp.aries.com/mcp"
    }
  }
}
```

Guide: [Claude Code](https://finance.dev/mcp-server/claude-code)

### ChatGPT

You need a ChatGPT plan that can create apps in **Developer mode**.

1. In ChatGPT, go to **Settings** > **Apps**. Turn on **Developer mode** if you don't see **Create app**. Click **Create app** and enter the name `Aries`, the MCP Server URL `https://mcp.aries.com/mcp`, and the authentication `OAuth`. Check **I understand and want to continue**, then click **Create**.
2. Click **Connect** on the Aries app. Sign in to Aries and click **Allow**.
3. In a new chat, turn on Aries and try: "What's in my Aries portfolio?"

Guide: [ChatGPT](https://finance.dev/mcp-server/chatgpt)

### Perplexity

You need a Perplexity plan that supports custom connectors.

1. In Perplexity, go to **Account settings** > **Connectors**. Click **+ Custom connector** > **Remote** and enter the name `Aries`, the MCP Server URL `https://mcp.aries.com/mcp`, and the authentication `OAuth 2.0`. Leave **Client ID** empty. Accept the notice and click **Add**.
2. Click the Aries connector. Sign in to Aries and click **Allow**.
3. Turn on Aries under **Sources** and try: "What's in my Aries portfolio?"

Guide: [Perplexity](https://finance.dev/mcp-server/perplexity)

### Cursor

1. Put this in `~/.cursor/mcp.json` (all projects) or `.cursor/mcp.json` (one project), then restart Cursor. The [Cursor guide](https://finance.dev/mcp-server/cursor) also has a one-click install link.

   ```json
   {
     "mcpServers": {
       "aries": {
         "url": "https://mcp.aries.com/mcp"
       }
     }
   }
   ```

2. In **Cursor Settings** > **Tools & MCP**, click **Connect** next to **aries**. Sign in to Aries in your browser and click **Allow**.
3. In Cursor's chat, try: "What's in my Aries portfolio?"

### Microsoft Copilot Studio

Copilot Studio signs in to Aries directly, so it needs its own Client ID and manual OAuth setup. It is the only app that does. Follow the [Copilot Studio guide](https://finance.dev/mcp-server/copilot-studio).

### Any Other MCP Client

Use the server URL `https://mcp.aries.com/mcp` with the Streamable HTTP transport. Sign-in is OAuth 2.1 with PKCE, and clients register themselves, so there is no Client ID to enter.

### Let Your AI Agent Set It Up

Coding agents such as Claude Code and Cursor can add Aries for you. Paste this prompt into your agent:

```text
Add the Aries MCP server to this agent. Server URL: `https://mcp.aries.com/mcp` (Streamable HTTP, OAuth sign-in, no API key or Client ID). Setup guide: `https://finance.dev/mcp-server`. Then start the Aries sign-in so I can log in and click Allow, or tell me exactly how to start it if you can't.
```

## What You Can Do

Aries MCP has about 150 tools. You don't call them yourself: ask in plain language and your AI picks the right ones.

- **Stocks and ETFs:** real-time quotes, price history from seconds to years, market movers, sector performance, and indices. ETF profiles, holdings, and sector and country exposure.
- **Stock screener:** screen stocks on about 700 fields, such as market cap, P/E, growth, margins, dividends, and analyst ratings.
- **Options:** screen chains by calls or puts, strike, expiry, and volume, with implied volatility, delta, and open interest. Find the day's top option gainers, the most-traded contracts, and unusual options activity. Chart volatility smiles and surfaces.
- **Prediction markets:** search event contracts on economic releases, Fed decisions, and elections, see live prices and price history, and place, change, or cancel orders.
- **Trading:** stocks, ETFs, and options with market, limit, stop, and stop-limit orders, fractional shares on stock market orders, option spreads with 2 to 4 legs, and a cost preview before you place an order.
- **Paper trading:** practice with an Aries simulation account, without real money.
- **Your account:** balances and buying power, positions with profit and loss, open orders, order history, and watchlists.
- **Investing research:** fundamentals, financial statements, analyst ratings and estimates, SEC EDGAR filings, earnings call transcripts, insider and institutional ownership, and short interest.
- **Events and economy:** earnings, economic, IPO, merger, and FDA calendars, plus inflation, Treasury yields, and other economic indicators.
- **Signals:** news and social sentiment, technical indicators, chart patterns, and support and resistance levels.
- **Alternative data:** congressional trading, lobbying, government contracts, patents, ESG scores, and supply chains.

## Example Prompts

**The Stock Market Today**

1. How is the stock market today?
2. What are today's top gainers and losers among stocks above $5 with at least 1 million shares traded?
3. What are the most active stocks over $1 today?
4. Which sectors are up the most today?
5. What's NVDA trading at?

**Stocks and ETFs**

1. Show AAPL's price history for the last 6 months.
2. What are the top holdings of SPY?
3. What is QQQ's sector exposure?
4. Find stocks with a market cap over $50 billion, a P/E under 15, and a dividend yield above 3%.

**Options**

1. Show near-the-money NVDA calls for the next monthly expiry with volume over 1,000.
2. Any unusual options activity in AMD?
3. Show TSLA's implied volatility smile.

**Investing Research**

1. Summarize Microsoft's latest earnings call.
2. Show Tesla's latest SEC filings.
3. Any insider selling at Apple this quarter?
4. What are analyst price targets and ratings for NVDA?
5. Which members of Congress have traded NVDA recently?
6. What's the news sentiment on TSLA?

**Economy and Calendars**

1. Which companies report earnings this week?
2. What's on the economic calendar for tomorrow?
3. How have 10-year Treasury yields moved over the last month?

**Prediction Markets**

1. What are the odds on the next Fed rate decision?
2. Which prediction markets are open on US inflation (CPI)?

**Your Account**

1. What's in my Aries portfolio?
2. What's my buying power?
3. Show my open orders and this week's order history.
4. Create a watchlist called "AI Stocks" with NVDA, MSFT, and GOOGL.

**Trading**

1. Buy 10 shares of AMZN with a limit at $180.
2. Sell 5 shares of TSLA at market.
3. Buy 0.5 shares of AAPL at market.
4. Buy 1 NVDA call expiring next month at the strike closest to the current price.
5. Place a bull call spread on SPY for next month: buy the at-the-money call and sell the call $10 above it.
6. Cancel my open order for MSFT.

**Paper Trading**

1. Use my paper trading account and buy 10 shares of AAPL.
2. Show the positions in my paper trading account.

Your AI shows you each order and waits for your OK before it places, changes, or cancels anything. See [How Trading Works](#how-trading-works).

## Available Tools

Every tool, by group. Each one is described on the [tools page](https://finance.dev/mcp-server/tools).

| Group | Tools |
|-------|-------|
| **Accounts and Orders** | `get_user_accounts`, `get_account_balances`, `get_account_positions`, `get_account_orders`, `get_account_orders_history`, `preview_order`, `place_order`, `update_order`, `cancel_order` |
| **Watchlists** | `get_watchlists`, `get_watchlist`, `create_watchlist`, `update_watchlist`, `delete_watchlist` |
| **Stock Prices and Market Data** | `search_symbols`, `get_quotes`, `get_equity_details`, `get_historical_bars`, `get_symbol_information`, `get_stocks_aggregates`, `get_stocks_open_close`, `get_stocks_previous_day`, `get_stocks_last_quote`, `get_stocks_unified_snapshot`, `get_stocks_grouped`, `get_market_status`, `get_market_holidays`, `get_market_breadth`, `get_net_inflow` |
| **Market Movers and Sectors** | `get_top_gainers`, `get_top_losers`, `get_most_active`, `get_sector_wise_change`, `get_sector_tickers` |
| **Stock Screener** | `screen_stocks`, `list_screener_tags` |
| **Indices** | `get_indices_groups`, `get_indices_list`, `get_indices_by_group`, `search_indices`, `get_indices_realtime_values`, `get_indices_bars`, `get_indices_chart_bars` |
| **Options** | `get_options_chain`, `get_options_snapshot_chain`, `get_options_contracts`, `get_options_expiry_dates`, `get_top_options_gainers_stocks`, `get_top_volume_options_stocks`, `get_top_volume_options_etfs`, `get_options_activity`, `get_options_unusual_activity`, `get_options_quotes`, `get_options_trades`, `get_options_last_trade`, `get_options_open_close`, `get_options_previous_day`, `get_iv_smile`, `get_volatility_surface` |
| **Company Research** | `get_company_profile`, `get_company_metrics`, `get_company_executives`, `get_peer_companies` |
| **Financial Statements** | `get_financial_statements`, `get_income_statements`, `get_cash_flow_statements`, `get_reported_financials`, `get_financial_ratios`, `get_revenue_breakdown`, `get_short_interest`, `get_short_volume` |
| **Analyst Ratings and Estimates** | `get_analyst_ratings`, `get_analyst_insights`, `get_price_target`, `get_upgrade_downgrade`, `get_eps_estimate`, `get_revenue_estimate`, `get_ebitda_estimate`, `get_ebit_estimate`, `get_earnings_surprises`, `get_bull_bear_signals` |
| **SEC Filings and Ownership** | `get_sec_filings`, `get_filing_similarity_index`, `get_insider_transactions`, `get_institutional_ownership`, `get_institutional_portfolio`, `get_fund_ownership`, `get_ownership_data` |
| **Earnings Calls and Presentations** | `list_stock_transcripts`, `get_transcript`, `get_earnings_call_live`, `get_presentation` |
| **Calendars and Corporate Events** | `get_earnings_calendar`, `get_conference_calls_calendar`, `get_economics_calendar`, `get_ipo_calendar`, `get_mergers_acquisitions_calendar`, `get_dividend_history`, `get_stock_splits`, `get_fda_advisory_committee_calendar` |
| **Economy** | `get_inflation`, `get_inflation_expectations`, `get_treasury_yields`, `get_historical_economic_indicator` |
| **News and Sentiment** | `get_news`, `get_news_sentiment`, `get_social_sentiment` |
| **Technical Analysis** | `get_technical_indicator_data`, `get_aggregate_technical_indicator`, `get_pattern_recognition`, `get_support_resistance` |
| **ETFs** | `get_etf_profile`, `get_etf_holdings`, `get_etf_sector_exposure`, `get_etf_country_exposure` |
| **Alternative Data** | `get_company_congressional_trading`, `get_company_lobbying`, `get_company_usa_spending`, `get_company_h1b_visa_application`, `get_stock_uspto_patent`, `get_stock_esg`, `get_stock_historical_esg`, `get_supply_chain`, `get_stock_earnings_quality_score`, `get_investment_theme`, `get_company_bank_branch`, `get_covid19_us_data` |
| **Prediction Markets** | `search_prediction_markets`, `list_prediction_categories`, `get_prediction_base_event`, `get_prediction_event_contracts`, `get_prediction_live_prices`, `get_prediction_historical_data`, `get_prediction_historical_data_batch`, `get_prediction_election_map`, `get_us_house_districts`, `get_prediction_positions`, `list_prediction_orders`, `list_prediction_order_history`, `get_prediction_order`, `get_prediction_order_updates`, `place_prediction_order`, `replace_prediction_order`, `cancel_prediction_order`, `mass_cancel_prediction_orders`, `list_prediction_mass_cancels`, `get_prediction_mass_cancel` |

These tools change something in your account: `place_order`, `update_order`, `cancel_order`, `place_prediction_order`, `replace_prediction_order`, `cancel_prediction_order`, `mass_cancel_prediction_orders`, `create_watchlist`, `update_watchlist`, and `delete_watchlist`. Every other tool only reads data.

## How Trading Works

1. **You ask.** For example: "Buy 10 shares of AMZN with a limit at $180."
2. **Your AI previews the order.** `preview_order` returns the estimated cost, fees, and buying-power impact.
3. **You confirm.** Aries tells your AI to show you the order and wait for your OK before placing it.
4. **The order goes to the market.** `place_order` sends it to your Aries account right away. You can then ask to change or cancel it while it is open.

Good to know:

- **Order types:** market, limit, stop, and stop-limit.
- **Fractional shares:** on stock market orders.
- **Options:** single contracts, and spreads with 2 to 4 legs such as verticals, straddles, strangles, butterflies, and condors.
- **Live or paper:** orders in a live account are real and use real money. Orders in an Aries simulation account are paper trades. Tell your AI which account to use.

Before you let an AI agent place orders without you watching, make each order wait for your approval. [Build a safe AI trading agent](https://finance.dev/guides/ai-trading-agent) shows how.

## Security and Privacy

- You sign in on the Aries website. Your AI app never sees your Aries password.
- Sign-in uses OAuth 2.1 with PKCE. There are no API keys to copy, share, or leak.
- Your AI can only use the tools listed above. Tools that change your account are named in [Available Tools](#available-tools).
- Aries tells your AI to show you each order and wait for your OK before placing it.
- To disconnect, remove the Aries connector from your AI app.

## FAQ

### What is Aries MCP?

Aries MCP is the official MCP server from Aries. It gives AI apps such as Claude, ChatGPT, Perplexity, and Cursor about 150 tools for stock market data, investing research, and trading in an Aries brokerage account. It is a remote server at `https://mcp.aries.com/mcp`, so there is nothing to install.

### Is Aries MCP the same as Finance.dev MCP?

Yes. Finance.dev is the Aries developer platform. There is one server, at `https://mcp.aries.com/mcp`.

### Which AI apps work with Aries MCP?

Any app that supports remote MCP servers with OAuth sign-in. There are step-by-step guides for Claude (Claude.ai, Claude Desktop, Claude mobile, and Claude Code), ChatGPT, Perplexity, Cursor, and Microsoft Copilot Studio.

### Can Claude AI or ChatGPT trade stocks for me?

Yes, once you connect Aries MCP. Your AI can preview, place, change, and cancel orders for stocks, ETFs, and options in your Aries account. Aries tells your AI to show you each order and wait for your OK before placing it.

### Can I ask about the stock market today?

Yes. Ask "How is the stock market today?" and your AI can check whether the market is open, where the S&P 500 stands, sector performance, market breadth, the top gainers and losers, and the most active stocks.

### Do I need an API key?

No. You sign in with your Aries account. There is no API key or Client ID to copy, except in Microsoft Copilot Studio.

### Do I need an Aries account?

Yes. You sign in with it, and trades and portfolio questions use that account.

### Can I paper trade?

Yes, if you have an Aries simulation account. Ask your AI to use your paper trading account. Orders there don't use real money.

### Are trades real?

Orders in a live account are real. Aries tells your AI to show you each order and wait for your OK before placing it.

### Does it support options trading?

Yes. Your AI can screen options chains, find unusual options activity, and place single-contract orders or spreads with 2 to 4 legs.

### Does it support prediction markets?

Yes. Your AI can search prediction markets on economic releases and elections, show live prices and price history, and place or cancel prediction orders.

### Does Aries MCP work with my Robinhood, Kalshi, or Polymarket account?

No. Aries MCP only works with Aries accounts. It can't see or trade in an account you hold at Robinhood, Kalshi, Polymarket, or any other broker or exchange.

### Does it support crypto?

No. Aries MCP covers stocks, ETFs, indices, options, and prediction markets.

### Is Aries MCP a stock market API?

No. Aries MCP is for using Aries from an AI app, with no code to write. To build your own app, use the [Aries API](https://finance.dev/api-reference): REST and WebSocket endpoints for accounts, orders, and market data.

### Do I need to run this code to use Aries MCP?

No. This repository is the source code of the hosted server. To use Aries MCP, connect your AI app to `https://mcp.aries.com/mcp`. If you want to run it anyway, see [Run It Yourself](#run-it-yourself).

## Troubleshooting

| Problem | Fix |
|---------|-----|
| "Couldn't connect" | Check the URL is exactly `https://mcp.aries.com/mcp`, with no slash at the end. |
| You closed the sign-in window | Remove the Aries connector, add it again, and sign in. |
| The AI doesn't use Aries | Make sure the Aries connector is turned on for your chat. |
| You're asked to sign in again | Click **Connect** and sign in. |
| Claude Code doesn't list **aries** in `/mcp` | Restart Claude Code. Run `claude mcp list` to check it was added. |
| Cursor doesn't open the browser after **Connect** | Cursor shows an **Open the URL** notification instead. Click it. |

## Run It Yourself

Most people don't need this section. To use Aries MCP, connect your AI app to the hosted server in [3 steps](#connect-in-3-steps). Follow the steps below only if you want to run the code in this repository on your own computer.

You need a Mac, Windows, or Linux computer and about 10 minutes. You don't need to install Python yourself.

### Step 1: Install uv

[uv](https://docs.astral.sh/uv/) is a free tool that installs Python and the libraries this project needs.

**Mac or Linux.** Open the Terminal app and paste:

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
```

**Windows.** Open PowerShell and paste:

```powershell
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
```

Close the window and open a new one. Then check that it worked:

```bash
uv --version
```

You should see `uv` followed by a version number. Other ways to install are in the [uv install guide](https://docs.astral.sh/uv/getting-started/installation/).

### Step 2: Get the Code

```bash
git clone https://github.com/Aries-Financial-inc/aries-mcp-server.git
cd aries-mcp-server
```

No Git? On the GitHub page, click **Code** > **Download ZIP**, unzip it, and open a terminal in that folder.

### Step 3: Install the Project

```bash
uv sync
```

uv downloads Python 3.13 if you don't have it, then the libraries. The first run takes a minute or two.

### Step 4: Start the Server

```bash
uv run python -m app.main
```

After about 10 seconds you'll see a line like `Uvicorn running on http://0.0.0.0:8001`. Leave this window open. To stop the server, press **Ctrl+C**.

### Step 5: Check That It Works

Open `http://localhost:8001/health` in your browser. You should see:

```json
{"status":"healthy","dependencies":{"audit_mongodb":"not_configured","oauth_mongodb":"not_configured"}}
```

### Step 6: Connect Your AI App

Use `http://localhost:8001/mcp` as the server URL in place of the hosted one. In Claude Code, for example:

```bash
claude mcp add --transport http aries-local http://localhost:8001/mcp --header "Authorization: Bearer YOUR_ARIES_ACCESS_TOKEN"
```

A server you run yourself has Aries sign-in turned off, so your AI app has to send an Aries access token with each request. That is what the `Authorization` header is for. The [Aries OAuth guide](https://finance.dev/api-reference/oauth2/overview) explains how to get a token. Without one, the tools are listed but every call returns `AUTH_UNAUTHORIZED`.

The hosted server does this sign-in for you, which is why it is the easier way.

### Change a Setting (Optional)

The server runs without any settings. To change one, create a file named `.env` in the project folder with only the lines you need. For example:

```text
MCP_SERVER_PORT=9000
PRIMARY_PREDICTION_TOOLS_ENABLED=true
```

Don't copy [sample-env](sample-env) as it is. It lists every setting with most values left blank, and blank values stop the server from starting. Copy only the lines you want and fill them in.

| Setting | Default | What It Does |
|---------|---------|--------------|
| `MCP_SERVER_HOST` | `0.0.0.0` | Host the server binds to |
| `MCP_SERVER_PORT` | `8001` | Port the server listens on |
| `FINANCE_API_BASE_URL` | `https://api.aries.com` | The Aries API the server calls |
| `TRADING_TOOLS_ENABLED` | `true` | Shows or hides the order tools |
| `PRIMARY_PREDICTION_TOOLS_ENABLED` | `false` | Shows or hides the prediction market and election tools |
| `LOG_LEVEL` | `INFO` | Logging level |

### Run With Docker (Optional)

If you use Docker, these two commands replace Steps 1 to 4:

```bash
docker build -t aries-mcp-server .
docker run -d --name aries-mcp-server -p 8001:8001 aries-mcp-server
```

The container runs as a non-root user.

### If It Doesn't Start

| Problem | Fix |
|---------|-----|
| `uv: command not found` | Close the terminal, open a new one, and try again. If it still fails, repeat Step 1. |
| "address already in use" | Another program is using port 8001. Put `MCP_SERVER_PORT=9000` in a `.env` file and use that port in the URLs. |
| An error that mentions `validation errors` | Your `.env` file has blank values. Remove the lines you didn't fill in. |
| Tools return `AUTH_UNAUTHORIZED` | Your AI app isn't sending an Aries access token. See Step 6. |

### For Contributors

The server is written in Python 3.13 with [FastMCP](https://gofastmcp.com). To lint your changes:

```bash
uv run ruff check .
```

Project layout:

```
app/                      Application entry point (app/main.py)
internal/
  config/                 Settings from environment variables
  transport/mcp/          MCP server, tools, tool descriptions, OAuth
  infra/                  Aries API client, storage, logging, metrics
frontend/authorize-ui/    OAuth authorize page (React)
server.json               MCP Registry listing (com.aries/mcp)
.well-known/mcp/          MCP manifest served by the server
```

## Disclosures

Aries MCP gives AI assistants data and tools. It does not give investment advice, and nothing an AI assistant says while using it is a recommendation from Aries. AI output can be wrong, so check prices, order details, and research before you act on them.

Orders placed in a live Aries account are real and use real money. All investing involves risk, including the loss of the money you invest. Options and prediction market contracts carry more risk and are not suitable for every investor. Paper trading uses a simulation account with no real money, and results there do not predict results in a live account.

See [aries.com](https://aries.com) for account agreements and full disclosures.

## Support

- Setup guides and docs: [finance.dev/mcp-server](https://finance.dev/mcp-server)
- Email: [support@aries.com](mailto:support@aries.com)
- Bugs in the server: open an issue in this repository
