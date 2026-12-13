"""Layer 2: Global Financial News Intelligence adapters, processor, and briefings."""

from trademind.intelligence.news.analyzer import NewsBriefingGenerator, build_news_analysis
from trademind.intelligence.news.processor import NewsProcessor, classify_credibility
from trademind.intelligence.news.providers import (
    FinnhubNewsAdapter,
    FMPNewsAdapter,
    MarketNewsAPIAdapter,
    NewsAPIAdapter,
    OfficialRSSNewsAdapter,
)
from trademind.intelligence.news.schemas import (
    NewsAnalysisReport,
    NewsBriefing,
    NewsCategory,
    ProcessedNewsItem,
    RawNewsArticle,
    SentimentLabel,
    SourceCredibilityTier,
)

__all__ = [
    "FMPNewsAdapter",
    "FinnhubNewsAdapter",
    "MarketNewsAPIAdapter",
    "NewsAPIAdapter",
    "NewsAnalysisReport",
    "NewsBriefing",
    "NewsBriefingGenerator",
    "NewsCategory",
    "NewsProcessor",
    "OfficialRSSNewsAdapter",
    "ProcessedNewsItem",
    "RawNewsArticle",
    "SentimentLabel",
    "SourceCredibilityTier",
    "build_news_analysis",
    "classify_credibility",
]
