"""Layer 2: Global Financial News Intelligence adapters, processor, and briefings."""

from trademind.intelligence.news.analyzer import NewsBriefingGenerator, build_news_analysis
from trademind.intelligence.news.processor import (
    NewsProcessor,
    classify_credibility,
    classify_financial_event,
    compute_relevance_score,
    normalize_url,
    score_asset_sentiment,
)
from trademind.intelligence.news.providers import (
    FinnhubNewsAdapter,
    FMPNewsAdapter,
    MarketNewsAPIAdapter,
    NewsAPIAdapter,
    OfficialRSSNewsAdapter,
)
from trademind.intelligence.news.schemas import (
    FinancialEventType,
    NewsAnalysisReport,
    NewsBriefing,
    NewsCategory,
    ProcessedNewsItem,
    RawNewsArticle,
    SentimentLabel,
    SourceCredibilityTier,
)
from trademind.intelligence.news.store import NewsStore

__all__ = [
    "FMPNewsAdapter",
    "FinancialEventType",
    "FinnhubNewsAdapter",
    "MarketNewsAPIAdapter",
    "NewsAPIAdapter",
    "NewsAnalysisReport",
    "NewsBriefing",
    "NewsBriefingGenerator",
    "NewsCategory",
    "NewsProcessor",
    "NewsStore",
    "OfficialRSSNewsAdapter",
    "ProcessedNewsItem",
    "RawNewsArticle",
    "SentimentLabel",
    "SourceCredibilityTier",
    "build_news_analysis",
    "classify_credibility",
    "classify_financial_event",
    "compute_relevance_score",
    "normalize_url",
    "score_asset_sentiment",
]
