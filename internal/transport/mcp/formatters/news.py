"""Viz-json formatters for news tools."""

from typing import Any, Dict, List

from ._format_helpers import _fmt_datetime_et, _fmt_int
from .chart_hints import DataCategory, with_chart_hints


def format_news_articles(data: Any) -> Dict[str, Any]:
    """
    Format news articles response to viz-json table format.
    
    News articles are key-value data with no chart compatibility.
    
    Args:
        data: API response (list or dict with articles)
    
    Returns:
        Dict with 'table' and 'chartHints' (None for key-value data)
    """
    articles = []
    if isinstance(data, list):
        articles = data
    elif isinstance(data, dict):
        articles = data.get("data", data.get("articles", data.get("items", [])))
        if isinstance(articles, dict):
            articles = [articles]
    
    if not articles:
        table = {
            "type": "table",
            "title": "News",
            "data": {
                "headers": ["Message"],
                "rows": [["No news articles found"]]
            }
        }
        return with_chart_hints(table, DataCategory.KEY_VALUE)
    
    # Curated columns
    headers = ["Title", "Body", "Symbols", "Type", "Timestamp"]

    rows = []
    for article in articles:
        if not isinstance(article, dict):
            continue
        # Join symbols list with ", "
        symbols = article.get("symbols", [])
        symbols_str = ", ".join(symbols) if isinstance(symbols, list) else str(symbols)
        rows.append([
            str(article.get("title", "")),
            str(article.get("body", "")),
            symbols_str,
            str(article.get("news_type", "")),
            _fmt_datetime_et(article.get("timestamp")),
        ])
    
    table = {
        "type": "table",
        "title": f"News ({len(articles)})",
        "data": {
            "headers": headers,
            "rows": rows
        }
    }
    
    return with_chart_hints(table, DataCategory.KEY_VALUE)


def format_news_sentiment(data: Any) -> Dict[str, Any]:
    """
    Format get_news_sentiment output as viz-json table with chart hints.
    
    Args:
        data: API response with sentiment data
    
    Returns:
        Dict with 'table' and 'chartHints' (DISTRIBUTION)
    """
    # Extract inner data
    inner_data: Dict[str, Any] = {}
    if isinstance(data, dict):
        inner_data = data.get("data", data)
    
    if not inner_data:
        table = {
            "type": "table",
            "title": "News Sentiment",
            "data": {
                "headers": ["Message"],
                "rows": [["No sentiment data available"]]
            }
        }
        return with_chart_hints(table, DataCategory.KEY_VALUE)
    
    symbol = inner_data.get("symbol", "Unknown")
    buzz = inner_data.get("buzz", {})
    sentiment = inner_data.get("sentiment", {})
    
    bullish_pct = sentiment.get("bullishPercent")
    bearish_pct = sentiment.get("bearishPercent")
    
    rows = [
        ["Symbol", symbol],
        ["Bullish %", f"{bullish_pct * 100:.1f}%" if bullish_pct is not None else ""],
        ["Bearish %", f"{bearish_pct * 100:.1f}%" if bearish_pct is not None else ""],
        ["Company News Score", f"{inner_data.get('companyNewsScore', 0):.2f}" if inner_data.get("companyNewsScore") else ""],
        ["Sector Avg News Score", f"{inner_data.get('sectorAverageNewsScore', 0):.2f}" if inner_data.get("sectorAverageNewsScore") else ""],
        ["Sector Avg Bullish %", f"{inner_data.get('sectorAverageBullishPercent', 0) * 100:.1f}%" if inner_data.get("sectorAverageBullishPercent") else ""],
        ["Buzz Score", f"{buzz.get('buzz', 0):.2f}" if buzz.get("buzz") else ""],
        ["Articles Last Week", _fmt_int(buzz.get("articlesInLastWeek")) if buzz.get("articlesInLastWeek") else ""],
        ["Weekly Average Articles", _fmt_int(buzz.get("weeklyAverage")) if buzz.get("weeklyAverage") else ""],
    ]
    
    # Filter out empty rows
    rows = [[k, v] for k, v in rows if v]
    
    table = {
        "type": "table",
        "title": f"News Sentiment - {symbol}",
        "data": {
            "headers": ["Metric", "Value"],
            "rows": rows
        }
    }
    
    # DISTRIBUTION data - bullish/bearish sentiment can be shown as pie
    return with_chart_hints(table, DataCategory.DISTRIBUTION, recommended="pie")