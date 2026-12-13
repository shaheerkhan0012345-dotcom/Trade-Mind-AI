"""Schemas for Global Financial News Intelligence, processing, and briefings."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, Field

from trademind.core.models import AssetClass, EventImpact, NewsItem


class NewsCategory(StrEnum):
    CRYPTO = "crypto"
    FOREX_MACRO = "forex_macro"
    STOCKS = "stocks"
    COMMODITIES = "commodities"
    REGULATORY = "regulatory"
    GENERAL = "general"


class SourceCredibilityTier(StrEnum):
    TIER_1_OFFICIAL = "tier_1_official"  # Central banks, SEC, CFTC, exchanges
    TIER_1_WIRE = "tier_1_wire"  # Reuters, Bloomberg, Dow Jones, FT
    TIER_2_FINANCIAL = "tier_2_financial"  # Established financial media
    TIER_3_GENERAL = "tier_3_general"  # General aggregators / blogs
    UNKNOWN = "unknown"


class SentimentLabel(StrEnum):
    BULLISH = "bullish"
    BEARISH = "bearish"
    NEUTRAL = "neutral"
    MIXED = "mixed"


class RawNewsArticle(BaseModel):
    """Normalized raw article retrieved from a news provider."""

    provider: str
    external_id: str
    headline: str
    publisher: str
    url: str
    published_at: datetime
    event_time: datetime | None = None
    summary: str = ""
    raw_symbols: list[str] = Field(default_factory=list)
    raw_category: str = ""
    is_delayed: bool = False


class ProcessedNewsItem(BaseModel):
    """Output of the 14-step news processing pipeline."""

    id: str
    headline: str
    publisher: str
    url: str
    published_at: datetime
    event_time: datetime | None = None
    duplicate_group_id: str
    credibility_tier: SourceCredibilityTier
    extracted_assets: list[str] = Field(default_factory=list)
    market_classes: list[AssetClass] = Field(default_factory=list)
    category: NewsCategory
    sentiment_label: SentimentLabel
    sentiment_score: float = Field(ge=-1.0, le=1.0)
    importance: EventImpact
    potential_impact: str
    correlation_note: str
    is_delayed: bool = False
    summary: str = ""

    def to_news_item(self) -> NewsItem:
        """Convert to core Layer 2 NewsItem contract."""
        return NewsItem(
            id=self.id,
            title=self.headline,
            source=self.publisher,
            published_at=self.published_at,
            url=self.url,
            symbols=self.extracted_assets,
            sentiment_score=self.sentiment_score,
            summary=self.summary or self.potential_impact,
        )


class NewsAnalysisReport(BaseModel):
    """Structured AI news analysis distinguishing facts, claims, and horizons."""

    headline: str
    publisher: str
    original_url: str
    publication_time: datetime
    event_time: datetime | None = None
    affected_assets: list[str] = Field(default_factory=list)
    verified_facts: list[str] = Field(default_factory=list)
    unverified_claims: list[str] = Field(default_factory=list)
    bullish_implications: list[str] = Field(default_factory=list)
    bearish_implications: list[str] = Field(default_factory=list)
    neutral_considerations: list[str] = Field(default_factory=list)
    expected_volatility_risks: list[str] = Field(default_factory=list)
    short_term_implications: str
    medium_term_implications: str
    long_term_implications: str
    observed_price_reaction: str


class NewsBriefing(BaseModel):
    """Structured news briefing (daily, breaking, asset-specific, or impact)."""

    briefing_type: str
    generated_at: datetime
    items: list[NewsAnalysisReport] = Field(default_factory=list)
    citations: list[str] = Field(default_factory=list)
    data_limitations: list[str] = Field(default_factory=list)
