"""News Tools for Finance.dev API.

This module contains news-related tools including news sentiment
and news articles.
"""

import asyncio
import html
import re
from typing import Any, Dict, List, Optional

from internal.infra.observability import get_logger
from internal.transport.mcp.formatters.news import (
    format_news_sentiment,
    format_news_articles,
)
from internal.transport.mcp.output_formats import format_output
from .filters import apply_filters
from .tools_common import api_request
from .server import mcp
from .tool_description_registry import tool_options
from .tools_error_handler import safe_tool

logger = get_logger(__name__)

DEFAULT_NEWS_LIMIT = 50
MAX_NEWS_FANOUT = 200


def _strip_html(text: str) -> str:
    """Strip HTML tags and unescape HTML entities from text."""
    clean = re.sub(r"<[^>]+>", "", text)
    return html.unescape(clean).strip()


async def _fetch_article_body(article: Dict[str, Any]) -> Dict[str, Any]:
    """Fetch full article by ID and enrich with stripped body text."""
    article_id = article.get("id")
    news_type = article.get("news_type", "news")
    if not article_id:
        return article
    try:
        resp = await api_request(
            "GET", f"/v1/news/{article_id}", params={"newsType": news_type}
        )
        resp.raise_for_status()
        full_article = resp.json()
        raw_body = full_article.get("body", "")
        article["body"] = _strip_html(raw_body) if raw_body else ""
    except Exception:
        logger.warning("Failed to fetch body for news article %s", article_id)
    return article


@mcp.tool(**tool_options("get_news_sentiment"))
@safe_tool
async def get_news_sentiment(symbol: str, output_type: int = 0) -> Dict[str, Any]:
    """
    Args:
        symbol: The trading symbol (e.g., AAPL, MSFT)
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    response = await api_request("GET", "/v1/news-sentiment", params={"symbol": symbol})
    response.raise_for_status()
    data = response.json()
    return format_output(format_news_sentiment(data), output_type)


@mcp.tool(**tool_options("get_news"))
@safe_tool
async def get_news(
    symbols: Optional[str] = None,
    topics: Optional[str] = None,
    limit: Optional[int] = None,
    sentiment: Optional[str] = None,
    importance: Optional[int] = None,
    output_type: int = 0
) -> Dict[str, Any]:
    """
    Args:
        symbols: Comma-separated list of stock symbols to filter news (e.g., "AAPL,GOOGL,MSFT") - optional
        topics: Comma-separated list of topics to filter news - optional
        limit: Maximum number of results, applied after the sentiment /
            importance filters (default 50, max 200) - optional
        output_type: Output format - 0=markdown (default), 1=viz-json, 2=chart data
    """
    params = {}
    if symbols:
        params["symbols"] = symbols
    if topics:
        params["topics"] = topics
    response = await api_request("GET", "/v1/news", params=params if params else None)
    response.raise_for_status()
    data = response.json()

    # Extract articles list and enrich each with full body text
    articles: List[Dict[str, Any]] = []
    if isinstance(data, list):
        articles = data
    elif isinstance(data, dict):
        articles = data.get("data", data.get("articles", data.get("items", [])))
        if isinstance(articles, dict):
            articles = [articles]

    # Filter against the complete fetch *before* the body-fetch fan-out and
    # before ``limit``: the cap bounds the filtered result, never the fetch,
    # so "50 negative articles" means up to 50 negatives, not the negatives
    # among the first 50 (F-051).
    articles = apply_filters(articles, sentiment=sentiment, importance=importance)

    # Cap the fan-out: without this, a wide window can produce hundreds of
    # parallel detail requests, blowing latency and inviting rate limits.
    # Non-positive limits fall back to the default (a negative slice bound
    # would otherwise keep nearly the whole feed and bypass the cap).
    page_size = limit if isinstance(limit, int) and limit > 0 else DEFAULT_NEWS_LIMIT
    effective_limit = min(page_size, MAX_NEWS_FANOUT)
    articles = articles[:effective_limit]

    if articles:
        articles = list(await asyncio.gather(*[_fetch_article_body(a) for a in articles]))

    return format_output(format_news_articles(articles), output_type)
